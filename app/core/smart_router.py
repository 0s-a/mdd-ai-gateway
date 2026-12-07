"""
Smart Model Router & Failover Engine (Model Routing & Adaptation Layer).

Grounds every routing & failover decision on:
  1. SSOT technical specs & empirical constraints (`registry.py` / `models_catalog`).
  2. Live `(channel_id, model_id)` quota & isolation state (`key_rotator` + `quota_tracker`).
  3. Per-model Circuit Breaker & EWMA TTFT telemetry + Role Profiles (`VIRTUAL_PROFILES`).
"""

import logging
import re
import sqlite3
import time
from dataclasses import dataclass, field

import httpx

from app.core import database, key_rotator, logging_setup, quota_tracker, registry, settings_store

log = logging.getLogger("smart_router")

ARABIC_RATIO_THRESHOLD = 0.50
LARGE_CTX_THRESHOLD = 6_000
MEDIUM_CTX_THRESHOLD = 3_000
GROQ_TPM_SAFE_LIMIT = 6_500

CB_FAILURE_THRESHOLD = 2
CB_COOLDOWN_SEC = 60.0
TTFT_EMA_ALPHA = 0.30
TTFT_SLOW_THRESHOLD_MS = 3500.0
MAX_FAILOVER_RETRIES = 3

VIRTUAL_PROFILES: tuple[str, ...] = (
    "mdd-auto",
    "mdd-coder",
    "mdd-architect",
    "mdd-compact",
    "mdd-council",
)

# Ranked role/intent candidate pools grounded in verified live model capabilities & constraints.
# Note: `gemini-3.8-flash` & `gemini-3.7-flash` are intentionally excluded from primary OpenAI-compat
# pools due to observed ReadTimeout hangs on 503 overload.
_ARCHITECT_POOL: tuple[str, ...] = (
    "gemini-4-hydrogen",
    "gemini-3.6-flash",
    "gemini-3.5-flash",
    "gemini-3-flash-preview",
    "nvidia/nemotron-3.5-super-vl:free",
    "openai/gpt-oss-120b",
    "stealth/tinsel-alpha",
    "nvidia/nemotron-3-ultra-550b-a55b:free",
)

_CODER_POOL: tuple[str, ...] = (
    "gemini-4-hydrogen",
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-3.6-flash",
    "openai/gpt-oss-20b",
    "openai/gpt-oss-120b",
    "nvidia/nemotron-3.5-super-vl:free",
    "recursive/flint-v1.1:free",
    "gemini-3.5-flash",
    "gemini-3-flash-preview",
)

_COMPACT_POOL: tuple[str, ...] = (
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-3.1-flash-lite-preview",
    "openai/gpt-oss-20b",
    "qwen/qwen3.8-27b",
    "gemini-4-hydrogen",
    "nvidia/nemotron-3.5-super-vl:free",
)

_VISION_POOL: tuple[str, ...] = (
    "gemini-4-hydrogen",
    "gemini-3.5-flash-lite",
    "gemini-3.6-flash",
    "gemini-3.5-flash",
    "nvidia/nemotron-3.5-super-vl:free",
    "gemma-4-31b-it",
    "stealth/tinsel-alpha",
)

_TOOLS_POOL: tuple[str, ...] = (
    "gemini-4-hydrogen",
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-3.6-flash",
    "openai/gpt-oss-20b",
    "openai/gpt-oss-120b",
    "nvidia/nemotron-3.5-super-vl:free",
    "recursive/flint-v1.1:free",
    "gemini-3.5-flash",
    "stealth/tinsel-alpha",
    "gemma-4-31b-it",
)

_JSON_ARABIC_POOL: tuple[str, ...] = (
    "allam-2-7b",
    "qwen/qwen3.8-27b",
    "openai/gpt-oss-20b",
    "gemini-3.5-flash-lite",
    "gemini-4-hydrogen",
    "nvidia/nemotron-3.5-super-vl:free",
)

_JSON_POOL: tuple[str, ...] = (
    "openai/gpt-oss-20b",
    "qwen/qwen3.8-27b",
    "gemini-3.5-flash-lite",
    "gemini-4-hydrogen",
    "gemini-3.6-flash",
    "nvidia/nemotron-3.5-super-vl:free",
    "recursive/flint-v1.1:free",
)

_ARABIC_CHAT_POOL: tuple[str, ...] = (
    "allam-2-7b",
    "gemini-3.5-flash-lite",
    "qwen/qwen3.8-27b",
    "gemini-4-hydrogen",
    "openai/gpt-oss-20b",
    "nvidia/nemotron-3.5-super-vl:free",
)

_LARGE_CTX_POOL: tuple[str, ...] = (
    "gemini-4-hydrogen",
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-3.6-flash",
    "gemini-3.5-flash",
    "nvidia/nemotron-3.5-super-vl:free",
    "gemma-4-31b-it",
    "stealth/tinsel-alpha",
    "gemini-3-flash-preview",
)

_SHORT_CHAT_POOL: tuple[str, ...] = (
    "qwen/qwen3.8-27b",
    "openai/gpt-oss-20b",
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-4-hydrogen",
    "nvidia/nemotron-3.5-super-vl:free",
    "gemma-4-26b-a4b-it",
)

_MEDIUM_CHAT_POOL: tuple[str, ...] = (
    "gemini-3.5-flash-lite",
    "gemini-4-hydrogen",
    "gemini-3.6-flash",
    "openai/gpt-oss-20b",
    "nvidia/nemotron-3.5-super-vl:free",
    "recursive/flint-v1.1:free",
    "gemini-3.5-flash",
)

FAILOVER_CHAIN: dict[str, str] = {
    "qwen/qwen3.8-27b":                       "openai/gpt-oss-20b",
    "openai/gpt-oss-120b":                    "gemini-4-hydrogen",
    "openai/gpt-oss-20b":                     "gemini-3.5-flash-lite",
    "allam-2-7b":                             "gemini-3.5-flash-lite",
    "gemini-4-hydrogen":                      "gemini-3.6-flash",
    "gemini-3.6-flash":                       "gemini-3.5-flash-lite",
    "gemini-3.5-flash":                       "gemini-4-hydrogen",
    "gemini-3.5-flash-lite":                  "gemini-4-hydrogen",
    "gemini-3.1-flash-lite":                  "gemini-3.5-flash-lite",
    "gemini-3-flash-preview":                 "gemini-4-hydrogen",
    "gemma-4-31b-it":                         "gemini-3.5-flash-lite",
    "gemma-4-26b-a4b-it":                     "gemini-3.5-flash-lite",
    "nvidia/nemotron-3.5-super-vl:free":      "gemini-4-hydrogen",
    "nvidia/nemotron-3-ultra-550b-a55b:free": "nvidia/nemotron-3.5-super-vl:free",
    "nvidia/nemotron-3.5-lightning:free":     "nvidia/nemotron-3.5-super-vl:free",
    "recursive/flint-v1.1:free":              "gemini-3.5-flash-lite",
    "stealth/tinsel-alpha":                   "nvidia/nemotron-3.5-super-vl:free",
    "google/gemma-4-31b-it:free":             "nvidia/nemotron-3.5-super-vl:free",
    "liquid/lfm-3-1.7b:free":                 "gemini-3.5-flash-lite",
}

CROSS_PROVIDER_FALLBACKS: tuple[str, ...] = (
    "gemini-4-hydrogen",
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "openai/gpt-oss-20b",
    "openai/gpt-oss-120b",
    "nvidia/nemotron-3.5-super-vl:free",
    "recursive/flint-v1.1:free",
    "gemini-3.6-flash",
    "gemma-4-31b-it",
    "gemini-3.5-flash",
    "allam-2-7b",
    "qwen/qwen3.8-27b",
)

# Backwards-compatible derived set sourced dynamically from SSOT
TOOL_CAPABLE_MODELS: frozenset[str] = frozenset(
    m["model_id"]
    for m in registry.list_models(status="active")
    if m.get("supports_tools") and m.get("endpoint_kind") == "chat"
)


# ─────────────────────── Circuit Breaker & TTFT State ───────────────────────

@dataclass
class ModelHealthState:
    state: str = "CLOSED"
    consecutive_failures: int = 0
    opened_at: float = 0.0
    half_open_in_flight: bool = False
    ttft_ema_ms: float | None = None
    last_ttft_ms: float | None = None
    total_success: int = 0
    total_failures: int = 0
    last_error_code: int | None = None
    last_updated: float = field(default_factory=time.time)


_health_registry: dict[str, ModelHealthState] = {}


def _get_health(model: str) -> ModelHealthState:
    if model not in _health_registry:
        _health_registry[model] = ModelHealthState()
    return _health_registry[model]


def is_model_available(model: str) -> bool:
    """Checks Circuit Breaker status (CLOSED / OPEN -> HALF_OPEN / HALF_OPEN)."""
    h = _get_health(model)
    now = time.monotonic()

    if h.state == "CLOSED":
        return True

    if h.state == "OPEN":
        cooldown_sec = float(settings_store.get_setting("cb_cooldown_sec") or CB_COOLDOWN_SEC)
        if (now - h.opened_at) >= cooldown_sec:
            h.state = "HALF_OPEN"
            h.half_open_in_flight = True
            h.last_updated = time.time()
            log.info("[CircuitBreaker] %s: OPEN → HALF_OPEN (probe allowed)", model)
            return True
        return False

    if not h.half_open_in_flight:
        h.half_open_in_flight = True
        return True
    return False


def record_success(model: str, ttft_ms: float) -> None:
    """Records a successful call, updates EWMA TTFT, and closes the breaker."""
    h = _get_health(model)
    prev_state = h.state
    h.state = "CLOSED"
    h.consecutive_failures = 0
    h.half_open_in_flight = False
    h.total_success += 1
    h.last_ttft_ms = round(ttft_ms, 1)
    h.last_updated = time.time()

    if h.ttft_ema_ms is None:
        h.ttft_ema_ms = round(ttft_ms, 1)
    else:
        h.ttft_ema_ms = round(
            (TTFT_EMA_ALPHA * ttft_ms) + ((1.0 - TTFT_EMA_ALPHA) * h.ttft_ema_ms),
            1,
        )

    if prev_state != "CLOSED":
        log.info("[CircuitBreaker] %s: %s → CLOSED (ttft=%.1fms)", model, prev_state, ttft_ms)


def record_failure(model: str, status_code: int = 500) -> None:
    """Records a failure and opens the breaker when threshold is reached."""
    h = _get_health(model)
    h.consecutive_failures += 1
    h.total_failures += 1
    h.last_error_code = status_code
    h.last_updated = time.time()

    fail_thresh = int(settings_store.get_setting("cb_failure_threshold") or CB_FAILURE_THRESHOLD)
    if h.state == "HALF_OPEN" or h.consecutive_failures >= fail_thresh:
        h.state = "OPEN"
        h.opened_at = time.monotonic()
        h.half_open_in_flight = False
        log.warning(
            "[CircuitBreaker] %s → OPEN (failures=%d, last_code=%d, cooldown=%ds)",
            model,
            h.consecutive_failures,
            status_code,
            int(settings_store.get_setting("cb_cooldown_sec") or CB_COOLDOWN_SEC),
        )


def get_model_ttft(model: str) -> float | None:
    h = _health_registry.get(model)
    return h.ttft_ema_ms if h else None


# ─────────────────────── Routing Log DB ───────────────────────

def _run_routing_db(fn):
    try:
        with database.db_connection() as conn:
            return fn(conn)
    except sqlite3.OperationalError:
        database.init_db()
        with database.db_connection() as conn:
            return fn(conn)


def log_routing_decision(
    requested: str,
    resolved: str,
    reason: str,
    est_tokens: int,
    has_tools: bool,
    arabic_ratio: float,
    decision_ms: float,
    *,
    request_id: str = "",
) -> int:
    req_id = request_id or logging_setup.get_request_id()

    def _op(conn: sqlite3.Connection) -> int:
        cur = conn.execute(
            """INSERT INTO routing_log
               (ts, requested, resolved, reason, est_tokens, has_tools, arabic_ratio, decision_ms, request_id, failover_used, final_model)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)""",
            (
                int(time.time()),
                requested,
                resolved,
                reason,
                est_tokens,
                int(has_tools),
                round(arabic_ratio, 3),
                round(decision_ms, 2),
                req_id,
                resolved,
            ),
        )
        conn.commit()
        return cur.lastrowid or 0

    try:
        return _run_routing_db(_op)
    except Exception as exc:
        log.warning("routing_log write failed: %s", exc)
        return 0


def update_routing_outcome(
    row_id: int,
    outcome: str,
    *,
    failover_used: bool | None = None,
    final_model: str | None = None,
) -> None:
    if not row_id:
        return
    fo_flag = 1 if failover_used else 0
    f_mod = (final_model or "").strip()

    def _op(conn: sqlite3.Connection) -> None:
        conn.execute(
            """UPDATE routing_log
               SET failover_used = CASE WHEN ? = 1 THEN 1 ELSE failover_used END,
                   final_model = CASE WHEN ? != '' THEN ? ELSE final_model END,
                   outcome = CASE
                       WHEN ? = 'success' AND (failover_used = 1 OR ? = 1) THEN 'failover'
                       ELSE ?
                   END
               WHERE id = ?""",
            (fo_flag, f_mod, f_mod, outcome, fo_flag, outcome, row_id),
        )
        conn.commit()

    try:
        _run_routing_db(_op)
    except Exception as exc:
        log.warning("routing_log update failed: %s", exc)


# ─────────────────────── Request Shape Analysis ───────────────────────

def estimate_tokens(messages: list[dict]) -> int:
    total_chars = 0
    for msg in messages:
        content = msg.get("content") or ""
        if isinstance(content, str):
            total_chars += len(content)
        elif isinstance(content, list):
            for part in content:
                if isinstance(part, dict) and part.get("type") == "text":
                    total_chars += len(part.get("text", ""))
        if msg.get("tool_calls"):
            import json as _json
            total_chars += len(_json.dumps(msg["tool_calls"]))
    return max(1, int(total_chars / 3.5))


_ARABIC_PATTERN = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF]+")
_WORD_PATTERN = re.compile(r"\w+")


def arabic_ratio(messages: list[dict]) -> float:
    text = " ".join(
        str(m.get("content", ""))
        for m in messages[-3:]
        if isinstance(m.get("content"), str)
    )
    all_words = _WORD_PATTERN.findall(text)
    if not all_words:
        return 0.0
    arabic_words = _ARABIC_PATTERN.findall(text)
    return len(arabic_words) / len(all_words)


def _has_vision_input(messages: list[dict]) -> bool:
    for msg in messages:
        content = msg.get("content")
        if isinstance(content, list):
            for part in content:
                if isinstance(part, dict) and part.get("type") in ("image_url", "image", "input_image"):
                    return True
    return False


# ─────────────────────── SSOT + Live Quota Eligibility ───────────────────────

def _supports_cap(model_id: str, cap: str) -> bool:
    meta = registry.get_model(model_id)
    if not meta:
        return True
    cap_map = {
        "tools": "supports_tools",
        "vision": "supports_vision",
        "reasoning": "supports_reasoning",
        "structured_outputs": "supports_json",
    }
    field_name = cap_map.get(cap)
    return bool(meta.get(field_name, False)) if field_name else True


def _fits_context(model_id: str, est_tokens: int) -> bool:
    meta = registry.get_model(model_id)
    if not meta or not meta.get("context_window"):
        return True
    return est_tokens < int(meta["context_window"] * 0.85)


def _is_model_eligible(
    model_id: str,
    *,
    est_tokens: int = 0,
    has_tools: bool = False,
    wants_json: bool = False,
    has_vision: bool = False,
    check_quota: bool = True,
    usage_snap: dict | None = None,
) -> bool:
    """Checks SSOT status/endpoint_kind/capabilities/context + Circuit Breaker + Live Quota."""
    meta = registry.get_model(model_id)
    if meta:
        if meta.get("status") != "active" or meta.get("endpoint_kind") != "chat":
            return False
        if meta.get("is_alias"):
            return False
    if has_tools and not _supports_cap(model_id, "tools"):
        return False
    if wants_json and not _supports_cap(model_id, "structured_outputs"):
        return False
    if has_vision and not _supports_cap(model_id, "vision"):
        return False
    if not _fits_context(model_id, est_tokens):
        return False
    if not is_model_available(model_id):
        return False

    # Enforce hard Groq/ITPM pre-check even when no DB channels are loaded (isolated unit tests)
    if meta and meta.get("provider_type") == 1 and est_tokens > GROQ_TPM_SAFE_LIMIT:
        return False

    if check_quota:
        active_ch = [c for c in key_rotator._load_active_channels() if model_id in c["models_set"]]
        if key_rotator._load_active_channels():
            if not active_ch:
                return False
            snap = usage_snap if usage_snap is not None else quota_tracker.fetch_usage_snapshot()
            has_ok_ch = any(
                quota_tracker.can_use_channel_model(c, model_id, est_input_tokens=est_tokens, usage_snap=snap)[0]
                for c in active_ch
            )
            if not has_ok_ch:
                return False
    return True


def is_model_eligible(
    model_id: str,
    *,
    est_tokens: int = 0,
    has_tools: bool = False,
    wants_json: bool = False,
    has_vision: bool = False,
    check_quota: bool = True,
    usage_snap: dict | None = None,
) -> bool:
    """Public check for model SSOT specs, capabilities, circuit breaker, and live quota eligibility."""
    return _is_model_eligible(
        model_id,
        est_tokens=est_tokens,
        has_tools=has_tools,
        wants_json=wants_json,
        has_vision=has_vision,
        check_quota=check_quota,
        usage_snap=usage_snap,
    )


def _select_from_pool(
    candidates: tuple[str, ...] | list[str],
    base_reason: str,
    *,
    est_tokens: int = 0,
    has_tools: bool = False,
    wants_json: bool = False,
    has_vision: bool = False,
) -> tuple[str | None, str]:
    usage_snap = quota_tracker.fetch_usage_snapshot()
    eligible: list[str] = []
    for mid in candidates:
        if _is_model_eligible(
            mid,
            est_tokens=est_tokens,
            has_tools=has_tools,
            wants_json=wants_json,
            has_vision=has_vision,
            check_quota=True,
            usage_snap=usage_snap,
        ):
            eligible.append(mid)

    if not eligible:
        return None, base_reason

    chosen = eligible[0]
    cand_ttft = get_model_ttft(chosen)
    slow_thresh = float(settings_store.get_setting("ttft_slow_threshold_ms") or TTFT_SLOW_THRESHOLD_MS)
    if cand_ttft and cand_ttft > slow_thresh:
        for alt in eligible[1:]:
            alt_ttft = get_model_ttft(alt)
            if alt_ttft is not None and (alt_ttft * 2.0) < cand_ttft:
                return alt, f"ttft_bypass({chosen}:{int(cand_ttft)}ms → {alt}:{int(alt_ttft)}ms)"

    return chosen, base_reason if chosen == candidates[0] else f"{base_reason} (fallback:{chosen})"


# ─────────────────────── Main Router Entrypoint ───────────────────────

async def pick_model(
    messages: list[dict],
    has_tools: bool = False,
    wants_json: bool = False,
    http_client: httpx.AsyncClient | None = None,
    requested_profile: str = "mdd-auto",
    sticky_model: str | None = None,
) -> tuple[str, str, int]:
    """Selects optimal verified model matching role profile, capabilities, context, breaker, and live quota."""
    t0 = time.monotonic()

    est_tokens = estimate_tokens(messages)
    ar_ratio = arabic_ratio(messages)
    has_vision = _has_vision_input(messages)
    large_ctx = int(settings_store.get_setting("large_ctx_threshold") or LARGE_CTX_THRESHOLD)

    def _finish(model: str, reason: str) -> tuple[str, str, int]:
        return _finalize(model, reason, est_tokens, has_tools, ar_ratio, t0, requested=requested_profile)

    # ── L0: Role Profiles & Sticky Session Affinity ────────────
    if requested_profile == "mdd-architect":
        m, r = _select_from_pool(
            _ARCHITECT_POOL,
            f"profile_architect ({est_tokens}t)",
            est_tokens=est_tokens,
            has_tools=has_tools,
            wants_json=wants_json,
            has_vision=has_vision,
        )
        if m:
            return _finish(m, r)

    if requested_profile == "mdd-compact":
        pool = _LARGE_CTX_POOL if est_tokens > 80_000 else _COMPACT_POOL
        m, r = _select_from_pool(
            pool,
            f"profile_compact ({est_tokens}t)",
            est_tokens=est_tokens,
            has_tools=has_tools,
            wants_json=wants_json,
            has_vision=has_vision,
        )
        if m:
            return _finish(m, r)

    if sticky_model and _is_model_eligible(
        sticky_model,
        est_tokens=est_tokens,
        has_tools=has_tools,
        wants_json=wants_json,
        has_vision=has_vision,
        check_quota=True,
    ):
        return _finish(sticky_model, f"sticky_session → {sticky_model}")

    if requested_profile == "mdd-coder":
        m, r = _select_from_pool(
            _CODER_POOL,
            f"profile_coder ({est_tokens}t)",
            est_tokens=est_tokens,
            has_tools=has_tools,
            wants_json=wants_json,
            has_vision=has_vision,
        )
        if m:
            return _finish(m, r)

    # ── L1: Structural Capabilities & Context Tiers ────────────
    if has_vision:
        m, r = _select_from_pool(
            _VISION_POOL,
            "vision_input",
            est_tokens=est_tokens,
            has_tools=has_tools,
            wants_json=wants_json,
            has_vision=True,
        )
        if m:
            return _finish(m, r)

    if has_tools:
        m, r = _select_from_pool(
            _TOOLS_POOL,
            f"has_tools ({est_tokens}t)",
            est_tokens=est_tokens,
            has_tools=True,
            wants_json=wants_json,
            has_vision=has_vision,
        )
        if m:
            return _finish(m, r)

    if wants_json and est_tokens < MEDIUM_CTX_THRESHOLD:
        pool = _JSON_ARABIC_POOL if ar_ratio >= ARABIC_RATIO_THRESHOLD else _JSON_POOL
        m, r = _select_from_pool(
            pool,
            f"json_mode ({est_tokens}t)",
            est_tokens=est_tokens,
            has_tools=False,
            wants_json=True,
            has_vision=has_vision,
        )
        if m:
            return _finish(m, r)

    if est_tokens > large_ctx:
        m, r = _select_from_pool(
            _LARGE_CTX_POOL,
            f"large_ctx ({est_tokens}t > {large_ctx})",
            est_tokens=est_tokens,
            has_tools=has_tools,
            wants_json=wants_json,
            has_vision=has_vision,
        )
        if m:
            return _finish(m, r)

    if ar_ratio >= ARABIC_RATIO_THRESHOLD:
        m, r = _select_from_pool(
            _ARABIC_CHAT_POOL,
            f"arabic ({ar_ratio:.0%})",
            est_tokens=est_tokens,
            has_tools=False,
            wants_json=wants_json,
            has_vision=has_vision,
        )
        if m:
            return _finish(m, r)

    if est_tokens < MEDIUM_CTX_THRESHOLD:
        m, r = _select_from_pool(
            _SHORT_CHAT_POOL,
            f"short_ctx ({est_tokens}t)",
            est_tokens=est_tokens,
            has_tools=has_tools,
            wants_json=wants_json,
            has_vision=has_vision,
        )
        if m:
            return _finish(m, r)

    m, r = _select_from_pool(
        _MEDIUM_CHAT_POOL,
        f"medium_ctx ({est_tokens}t)",
        est_tokens=est_tokens,
        has_tools=has_tools,
        wants_json=wants_json,
        has_vision=has_vision,
    )
    if m:
        return _finish(m, r)

    # ── L2: Cross-Provider & Dynamic Catalog Fallback ──────────
    fb = pick_healthy_fallback(
        has_tools=has_tools,
        wants_json=wants_json,
        has_vision=has_vision,
        est_tokens=est_tokens,
    )
    return _finish(fb, f"fallback_catalog (tokens={est_tokens})")


def _finalize(
    model: str,
    reason: str,
    est_tokens: int,
    has_tools: bool,
    ar_ratio: float,
    t0: float,
    requested: str = "mdd-auto",
) -> tuple[str, str, int]:
    decision_ms = (time.monotonic() - t0) * 1000
    row_id = log_routing_decision(
        requested=requested,
        resolved=model,
        reason=reason,
        est_tokens=est_tokens,
        has_tools=has_tools,
        arabic_ratio=ar_ratio,
        decision_ms=decision_ms,
    )
    log.info("[SmartRouter] %s → %s (%.1fms)", reason, model, decision_ms)
    return model, reason, row_id


# ─────────────────────── Failover ───────────────────────

def pick_healthy_fallback(
    exclude: set[str] | None = None,
    *,
    has_tools: bool = False,
    wants_json: bool = False,
    has_vision: bool = False,
    est_tokens: int = 0,
) -> str:
    """Selects first available cross-provider fallback matching capability, context, and quota gates."""
    skip = exclude or set()
    usage_snap = quota_tracker.fetch_usage_snapshot()

    # 1. Strict quota + capability + circuit-breaker check
    for m in CROSS_PROVIDER_FALLBACKS:
        if m not in skip and _is_model_eligible(
            m,
            est_tokens=est_tokens,
            has_tools=has_tools,
            wants_json=wants_json,
            has_vision=has_vision,
            check_quota=True,
            usage_snap=usage_snap,
        ):
            return m

    # 2. Scan active verified models from registry
    for spec in registry.list_models(endpoint_kind="chat", status="active"):
        m = spec["model_id"]
        if m not in skip and _is_model_eligible(
            m,
            est_tokens=est_tokens,
            has_tools=has_tools,
            wants_json=wants_json,
            has_vision=has_vision,
            check_quota=True,
            usage_snap=usage_snap,
        ):
            return m

    # 3. Relax quota check if all channels saturated, still enforcing capability + context + breaker
    for m in CROSS_PROVIDER_FALLBACKS:
        if m not in skip and _is_model_eligible(
            m,
            est_tokens=est_tokens,
            has_tools=has_tools,
            wants_json=wants_json,
            has_vision=has_vision,
            check_quota=False,
        ):
            return m

    for m in CROSS_PROVIDER_FALLBACKS:
        if m not in skip:
            return m
    return "gemini-3.5-flash-lite"


def get_failover(
    model: str,
    exclude: set[str] | None = None,
    has_tools: bool = False,
    est_tokens: int = 0,
    wants_json: bool = False,
    has_vision: bool = False,
) -> str | None:
    """Returns next healthy, quota-eligible failover target matching request constraints."""
    skip = set(exclude or set()) | {model}
    usage_snap = quota_tracker.fetch_usage_snapshot()

    # Walk configured failover chain first
    nxt = FAILOVER_CHAIN.get(model)
    visited = {model}
    while nxt and nxt not in visited:
        if nxt not in skip and _is_model_eligible(
            nxt,
            est_tokens=est_tokens,
            has_tools=has_tools,
            wants_json=wants_json,
            has_vision=has_vision,
            check_quota=True,
            usage_snap=usage_snap,
        ):
            return nxt
        visited.add(nxt)
        nxt = FAILOVER_CHAIN.get(nxt)

    return pick_healthy_fallback(
        exclude=skip,
        has_tools=has_tools,
        wants_json=wants_json,
        has_vision=has_vision,
        est_tokens=est_tokens,
    )


_UNSAFE_OPENAI_COMPAT_MODELS: frozenset[str] = frozenset({"gemini-3.8-flash", "gemini-3.7-flash"})
_SYNTHESIZER_POOL: tuple[str, ...] = (
    "gemini-3.6-flash",
    "gemini-3.5-flash-lite",
    "gemini-4-hydrogen",
    "openai/gpt-oss-120b",
    "nvidia/nemotron-3.5-super-vl:free",
)


def pick_escalation_model(
    *,
    exclude: set[str] | None = None,
    est_tokens: int = 0,
    has_tools: bool = True,
    wants_json: bool = False,
    has_vision: bool = False,
) -> str | None:
    """Selects a stronger eligible escalation model avoiding unsafe OpenAI-compat hangs and exclusions."""
    skip = set(exclude or set()) | _UNSAFE_OPENAI_COMPAT_MODELS
    usage_snap = quota_tracker.fetch_usage_snapshot()
    for mid in _ARCHITECT_POOL:
        if mid not in skip and _is_model_eligible(
            mid,
            est_tokens=est_tokens,
            has_tools=has_tools,
            wants_json=wants_json,
            has_vision=has_vision,
            check_quota=True,
            usage_snap=usage_snap,
        ):
            return mid
    fb = pick_healthy_fallback(
        exclude=skip,
        has_tools=has_tools,
        wants_json=wants_json,
        has_vision=has_vision,
        est_tokens=est_tokens,
    )
    if fb and fb not in skip and _is_model_eligible(
        fb,
        est_tokens=est_tokens,
        has_tools=has_tools,
        wants_json=wants_json,
        has_vision=has_vision,
        check_quota=False,
    ):
        return fb
    return None


def pick_synthesizer_model(
    *,
    exclude: set[str] | None = None,
    est_tokens: int = 0,
) -> str | None:
    """Selects an eligible synthesizer model for multi-model council outputs."""
    skip = set(exclude or set()) | _UNSAFE_OPENAI_COMPAT_MODELS
    usage_snap = quota_tracker.fetch_usage_snapshot()
    for mid in _SYNTHESIZER_POOL:
        if mid not in skip and _is_model_eligible(
            mid,
            est_tokens=est_tokens,
            check_quota=True,
            usage_snap=usage_snap,
        ):
            return mid
    fb = pick_healthy_fallback(exclude=skip, est_tokens=est_tokens)
    return fb if (fb and fb not in skip) else None


# ─────────────────────── Dashboard Telemetry ───────────────────────

def get_routing_stats() -> dict:
    now_mono = time.monotonic()
    model_health = []
    open_circuits = 0
    cd_sec = float(settings_store.get_setting("cb_cooldown_sec") or CB_COOLDOWN_SEC)

    for m_id, h in sorted(_health_registry.items()):
        state = h.state
        cooldown_rem = 0
        if state == "OPEN":
            rem = cd_sec - (now_mono - h.opened_at)
            if rem > 0:
                cooldown_rem = int(round(rem))
                open_circuits += 1
            else:
                state = "HALF_OPEN"

        model_health.append({
            "model": m_id,
            "state": state,
            "ttft_ms": h.ttft_ema_ms,
            "last_ttft_ms": h.last_ttft_ms,
            "failures": h.consecutive_failures,
            "total_success": h.total_success,
            "total_failures": h.total_failures,
            "cooldown_rem": cooldown_rem,
        })

    try:
        since_24h = int(time.time()) - 86400

        def _query(conn: sqlite3.Connection):
            total = conn.execute("SELECT COUNT(*) FROM routing_log WHERE ts >= ?", (since_24h,)).fetchone()[0]
            failovers = conn.execute(
                "SELECT COUNT(*) FROM routing_log WHERE ts >= ? AND (failover_used = 1 OR outcome = 'failover')",
                (since_24h,),
            ).fetchone()[0]
            avg_ms = conn.execute("SELECT AVG(decision_ms) FROM routing_log WHERE ts >= ?", (since_24h,)).fetchone()[0]
            last = conn.execute(
                "SELECT COALESCE(NULLIF(final_model, ''), resolved), reason, decision_ms, ts FROM routing_log ORDER BY id DESC LIMIT 1"
            ).fetchone()
            top_models = conn.execute(
                """SELECT COALESCE(NULLIF(final_model, ''), resolved) as eff_model, COUNT(*) as cnt
                   FROM routing_log WHERE ts >= ?
                   GROUP BY eff_model ORDER BY cnt DESC LIMIT 5""",
                (since_24h,),
            ).fetchall()
            return total, failovers, avg_ms, last, top_models

        total, failovers, avg_ms, last, top_models = _run_routing_db(_query)

        return {
            "total_decisions_24h": total,
            "failover_count_24h": failovers,
            "avg_decision_ms": round(avg_ms or 0, 2),
            "last_resolved": last[0] if last else None,
            "last_reason": last[1] if last else None,
            "last_decision_ms": round(last[2], 2) if last else None,
            "last_ts": last[3] if last else None,
            "top_models": [{"model": r[0], "count": r[1]} for r in top_models],
            "open_circuits": open_circuits,
            "model_health": model_health,
        }
    except Exception as exc:
        log.warning("routing_stats failed: %s", exc)
        return {
            "total_decisions_24h": 0,
            "failover_count_24h": 0,
            "avg_decision_ms": 0,
            "last_resolved": None,
            "last_reason": None,
            "last_decision_ms": None,
            "last_ts": None,
            "top_models": [],
            "open_circuits": open_circuits,
            "model_health": model_health,
        }
