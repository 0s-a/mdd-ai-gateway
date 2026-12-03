"""
محرك التوجيه الذكي لـ mdd-auto
يعمل بثلاثة مستويات متتالية مع حماية Circuit Breaker وتتبع TTFT:
  L1 — توجيه بالبنية  (قبل الإرسال)
  L2 — توجيه بالحصص  (قراءة DB لحظية)
  L3 — Circuit Breaker + TTFT + Failover Chain

قاعدة بيانات القرارات (routing_log) تُبنى تلقائياً في نفس مجلد DB الرئيسي.
"""

import asyncio
import logging
import re
import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from app.core import metadata_loader, settings_store
from app.core.database import get_connection, init_db

log = logging.getLogger("smart_router")

# ─────────────────────── ثوابت التوجيه ───────────────────────

ARABIC_RATIO_THRESHOLD = 0.50
LARGE_CTX_THRESHOLD = 6_000
MEDIUM_CTX_THRESHOLD = 3_000
GROQ_TPM_SAFE_LIMIT = 6_500

# إعدادات Circuit Breaker & TTFT
CB_FAILURE_THRESHOLD = 3         # عدد الأخطاء المتتالية لفتح الدائرة
CB_COOLDOWN_SEC = 60.0           # مدة العزل المؤقت بالثواني
TTFT_EMA_ALPHA = 0.30            # معامل المتوسط المتحرك الأسي لـ TTFT
TTFT_SLOW_THRESHOLD_MS = 3500.0  # عتبة اعتبار النموذج متباطئاً

FAILOVER_CHAIN: dict[str, str] = {
    "qwen/qwen3.8-27b":                       "gemini-3.5-flash-lite",
    "openai/gpt-oss-120b":                    "gemini-3.5-flash",
    "openai/gpt-oss-20b":                     "gemini-3.5-flash-lite",
    "gemini-3.8-flash":                       "gemini-3.5-flash",
    "gemini-3.5-flash":                       "gemini-3.5-flash-lite",
    "gemini-3.5-flash-lite":                  "openai/gpt-oss-120b",
    "gemma-4-31b-it":                         "gemini-3.5-flash-lite",
    "allam-2-7b":                             "gemini-3.5-flash-lite",
    "nvidia/nemotron-3-ultra-550b-a55b:free": "gemini-3.8-flash",
    "nvidia/nemotron-3.5-lightning:free":     "google/gemma-4-31b-it:free",
    "google/gemma-4-31b-it:free":             "qwen/qwen3.8-27b",
    "liquid/lfm-3-1.7b:free":                 "gemini-3.5-flash-lite",
}

CROSS_PROVIDER_FALLBACKS: tuple[str, ...] = (
    "gemini-3.5-flash-lite",
    "openai/gpt-oss-120b",
    "qwen/qwen3.8-27b",
    "nvidia/nemotron-3.5-lightning:free",
    "google/gemma-4-31b-it:free",
)

VIRTUAL_PROFILES: tuple[str, ...] = (
    "mdd-auto",
    "mdd-coder",
    "mdd-architect",
    "mdd-compact",
    "mdd-council",
)

TOOL_CAPABLE_MODELS: frozenset[str] = frozenset({
    "gemini-3.5-flash",
    "gemini-3.5-flash-lite",
    "gemini-3.8-flash",
    "openai/gpt-oss-120b",
    "qwen/qwen3.8-27b",
    "nvidia/nemotron-3-ultra-550b-a55b:free",
    "nvidia/nemotron-3.5-lightning:free",
})

_GROQ_LOW_TPM_MODELS: frozenset[str] = frozenset({
    "openai/gpt-oss-120b",
    "openai/gpt-oss-20b",
    "qwen/qwen3.8-27b",
    "allam-2-7b",
})

MAX_FAILOVER_RETRIES = 3

# ─────────────────────── Circuit Breaker & TTFT State ───────────────────────

@dataclass
class ModelHealthState:
    state: str = "CLOSED"                 # CLOSED | OPEN | HALF_OPEN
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
    """
    يتحقق مما إذا كان النموذج متاحاً وفق حالة Circuit Breaker:
      - CLOSED    → متاح
      - OPEN      → معزول حتى ينقضي CB_COOLDOWN_SEC، بعدها ينتقل إلى HALF_OPEN
      - HALF_OPEN → يسمح بطلب اختبار واحد فقط في نفس اللحظة
    """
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

    # HALF_OPEN
    if not h.half_open_in_flight:
        h.half_open_in_flight = True
        return True
    return False


def record_success(model: str, ttft_ms: float) -> None:
    """يسجّل نجاح طلب ويُحدّث متوسط TTFT ويغلق الدائرة إن كانت مفتوحة."""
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
    """يسجّل فشل طلب ويفتح الدائرة عند بلوغ الحد أو فشل اختبار HALF_OPEN."""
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
            model, h.consecutive_failures, status_code, int(CB_COOLDOWN_SEC),
        )


def get_model_ttft(model: str) -> float | None:
    """يعيد متوسط TTFT بالمللي ثانية أو None."""
    h = _health_registry.get(model)
    return h.ttft_ema_ms if h else None


# ─────────────────────── Routing Log DB ───────────────────────

_routing_conn: sqlite3.Connection | None = None


def _get_routing_db() -> sqlite3.Connection:
    global _routing_conn
    if _routing_conn is None:
        init_db()
        _routing_conn = get_connection()
    return _routing_conn


def log_routing_decision(
    requested: str,
    resolved: str,
    reason: str,
    est_tokens: int,
    has_tools: bool,
    arabic_ratio: float,
    decision_ms: float,
) -> int:
    """يسجّل قرار التوجيه ويعيد رقم الصف للتحديث لاحقاً."""
    try:
        conn = _get_routing_db()
        cur = conn.execute(
            """INSERT INTO routing_log
               (ts, requested, resolved, reason, est_tokens, has_tools, arabic_ratio, decision_ms)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                int(time.time()),
                requested,
                resolved,
                reason,
                est_tokens,
                int(has_tools),
                round(arabic_ratio, 3),
                round(decision_ms, 2),
            ),
        )
        conn.commit()
        return cur.lastrowid or 0
    except Exception as exc:
        log.warning("routing_log write failed: %s", exc)
        return 0


def update_routing_outcome(row_id: int, outcome: str) -> None:
    """يحدّث نتيجة القرار بعد انتهاء الطلب (success/failover/error)."""
    if not row_id:
        return
    try:
        conn = _get_routing_db()
        conn.execute(
            "UPDATE routing_log SET outcome=? WHERE id=?", (outcome, row_id)
        )
        conn.commit()
    except Exception as exc:
        log.warning("routing_log update failed: %s", exc)


# ─────────────────────── تقدير التوكنات ───────────────────────

def estimate_tokens(messages: list[dict]) -> int:
    """تقدير سريع لعدد التوكنات (~3.5 حرف لكل توكن)."""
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


# ─────────────────────── كشف اللغة العربية ───────────────────────

_ARABIC_PATTERN = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF]+")
_WORD_PATTERN = re.compile(r"\w+")


def arabic_ratio(messages: list[dict]) -> float:
    """نسبة الكلمات العربية من إجمالي الكلمات في آخر 3 رسائل."""
    text = " ".join(
        str(m.get("content", "")) for m in messages[-3:]
        if isinstance(m.get("content"), str)
    )
    all_words = _WORD_PATTERN.findall(text)
    if not all_words:
        return 0.0
    arabic_words = _ARABIC_PATTERN.findall(text)
    return len(arabic_words) / len(all_words)


# ─────────────────────── قراءة حصص Groq من DB ───────────────────────

def _read_groq_tpm_used() -> int:
    """Estimate Groq TPM used in the last 60 seconds from mdd_gateway.db."""
    try:
        conn = get_connection()
        since = int(time.time()) - 60
        cur = conn.execute(
            """SELECT COALESCE(SUM(prompt_tokens + completion_tokens), 0) FROM logs
               WHERE channel_id IN (SELECT id FROM channels WHERE type=1)
               AND created_at >= ?""",
            (since,),
        )
        total = cur.fetchone()[0]
        conn.close()
        return total
    except Exception as exc:
        log.debug("groq tpm read failed: %s", exc)
        return 0


# ─────────────────────── فحص الصحة و TTFT للمرشح ───────────────────────

def pick_healthy_fallback(exclude: set[str] | None = None) -> str:
    """Selects the first available cross-provider fallback model not in `exclude`."""
    skip = exclude or set()
    for m in CROSS_PROVIDER_FALLBACKS:
        if m not in skip and is_model_available(m):
            return m
    for m in CROSS_PROVIDER_FALLBACKS:
        if m not in skip:
            return m
    return "openai/gpt-oss-120b"


def _select_healthy_model(candidate: str, base_reason: str) -> tuple[str, str]:
    """
    يتحقق من:
      1. حالة Circuit Breaker للمرشح؛ إن كان OPEN يقفز فوراً لأول بديل متاح.
      2. تباطؤ TTFT؛ إذا تجاوز TTFT_SLOW_THRESHOLD_MS وكان البديل أسرع بوضوح يتحول إليه.
    """
    current = candidate
    visited = {current}

    while not is_model_available(current):
        nxt = FAILOVER_CHAIN.get(current)
        if not nxt or nxt in visited:
            alt_fb = pick_healthy_fallback(exclude=visited)
            return alt_fb, f"circuit_open({candidate}) → {alt_fb}"
        visited.add(nxt)
        current = nxt

    if current != candidate:
        return current, f"circuit_open({candidate}) → {current}"

    # فحص TTFT: هل النموذج المختار متباطئ مقارنة بالبديل؟
    cand_ttft = get_model_ttft(current)
    alt = FAILOVER_CHAIN.get(current)
    slow_thresh = float(settings_store.get_setting("ttft_slow_threshold_ms") or TTFT_SLOW_THRESHOLD_MS)
    if cand_ttft and cand_ttft > slow_thresh and alt and is_model_available(alt):
        alt_ttft = get_model_ttft(alt)
        if alt_ttft is not None and (alt_ttft * 2.0) < cand_ttft:
            return alt, f"ttft_bypass({current}:{int(cand_ttft)}ms → {alt}:{int(alt_ttft)}ms)"

    return current, base_reason


def _has_vision_input(messages: list[dict]) -> bool:
    """يكتشف وجود صور في الرسائل (image_url / image)."""
    for msg in messages:
        content = msg.get("content")
        if isinstance(content, list):
            for part in content:
                if isinstance(part, dict) and part.get("type") in ("image_url", "image", "input_image"):
                    return True
    return False


def _supports_cap(model_id: str, cap: str) -> bool:
    meta = metadata_loader.get_model_metadata(model_id)
    if not meta:
        return True
    return bool(meta.get("capabilities", {}).get(cap, False))


def _fits_context(model_id: str, est_tokens: int) -> bool:
    meta = metadata_loader.get_model_metadata(model_id)
    if not meta or not meta.get("context_window"):
        return True
    return est_tokens < int(meta["context_window"] * 0.85)


# ─────────────────────── منطق التوجيه الرئيسي ───────────────────────

async def pick_model(
    messages: list[dict],
    has_tools: bool = False,
    wants_json: bool = False,
    http_client: httpx.AsyncClient | None = None,
    requested_profile: str = "mdd-auto",
    sticky_model: str | None = None,
) -> tuple[str, str, int]:
    """يختار أفضل نموذج متاح مع مراعاة الدور (Role Profile)، البنية، الجلسة، الحصص، Circuit Breaker و TTFT."""
    t0 = time.monotonic()

    est_tokens = estimate_tokens(messages)
    ar_ratio = arabic_ratio(messages)
    has_vision = _has_vision_input(messages)

    # ── L0: Role Profiles & Sticky Session Affinity ────────────
    if requested_profile == "mdd-architect":
        pref = "gemini-3.8-flash" if _fits_context("gemini-3.8-flash", est_tokens) else "gemini-3.5-flash"
        model, reason = _select_healthy_model(pref, f"profile_architect ({est_tokens}t) → {pref}")
        return _finalize(model, reason, est_tokens, has_tools, ar_ratio, t0)

    if requested_profile == "mdd-compact":
        if est_tokens <= LARGE_CTX_THRESHOLD:
            model, reason = _select_healthy_model("gemini-3.5-flash-lite", f"profile_compact_small ({est_tokens}t)")
        else:
            model, reason = _select_healthy_model("gemini-3.5-flash-lite", f"profile_compact_large ({est_tokens}t)")
        return _finalize(model, reason, est_tokens, has_tools, ar_ratio, t0)

    if sticky_model and is_model_available(sticky_model) and _fits_context(sticky_model, est_tokens):
        if not has_tools or sticky_model in TOOL_CAPABLE_MODELS:
            return _finalize(sticky_model, f"sticky_session → {sticky_model}", est_tokens, has_tools, ar_ratio, t0)

    if requested_profile == "mdd-coder":
        model, reason = _select_healthy_model("gemini-3.5-flash", f"profile_coder ({est_tokens}t) → gemini-3.5-flash")
        return _finalize(model, reason, est_tokens, has_tools, ar_ratio, t0)

    # ── L1: توجيه بالقدرات والبنية ─────────────────────────────
    if has_vision:
        candidate = "gemini-3.5-flash" if _supports_cap("gemini-3.5-flash", "vision") else "gemini-3.5-flash-lite"
        model, reason = _select_healthy_model(candidate, f"vision_input → {candidate}")
        return _finalize(model, reason, est_tokens, has_tools, ar_ratio, t0)

    if has_tools:
        model, reason = _select_healthy_model(
            "gemini-3.5-flash", "has_tools → gemini-3.5-flash (Tool Calling)"
        )
        return _finalize(model, reason, est_tokens, has_tools, ar_ratio, t0)

    large_ctx = int(settings_store.get_setting("large_ctx_threshold") or LARGE_CTX_THRESHOLD)
    if est_tokens > large_ctx:
        model, reason = _select_healthy_model(
            "gemini-3.5-flash",
            f"large_ctx ({est_tokens}t > {large_ctx}) → gemini-3.5-flash",
        )
        return _finalize(model, reason, est_tokens, has_tools, ar_ratio, t0)

    loop = asyncio.get_event_loop()
    groq_tpm = await loop.run_in_executor(None, _read_groq_tpm_used)
    groq_safe = int(settings_store.get_setting("groq_tpm_safe_limit") or GROQ_TPM_SAFE_LIMIT)
    groq_tpm_ok = groq_tpm < groq_safe

    if wants_json and est_tokens < MEDIUM_CTX_THRESHOLD and groq_tpm_ok and _supports_cap("qwen/qwen3.8-27b", "structured_outputs"):
        model, reason = _select_healthy_model(
            "qwen/qwen3.8-27b",
            f"json_mode ({est_tokens}t) + groq_ok → qwen3.8-27b",
        )
        return _finalize(model, reason, est_tokens, has_tools, ar_ratio, t0)

    if ar_ratio >= ARABIC_RATIO_THRESHOLD:
        if groq_tpm_ok and _fits_context("allam-2-7b", est_tokens):
            candidate = "allam-2-7b"
            base_reason = f"arabic ({ar_ratio:.0%}) + groq_ok → allam-2-7b"
        else:
            candidate = "gemini-3.5-flash-lite"
            base_reason = f"arabic ({ar_ratio:.0%}) + ctx/groq → gemini-3.5-flash-lite"
        model, reason = _select_healthy_model(candidate, base_reason)
        return _finalize(model, reason, est_tokens, has_tools, ar_ratio, t0)

    # ── L2: فحص حصص Groq ─────────────────────────────────────
    if est_tokens < MEDIUM_CTX_THRESHOLD and groq_tpm_ok:
        model, reason = _select_healthy_model(
            "qwen/qwen3.8-27b",
            f"short_ctx ({est_tokens}t) + groq_tpm_ok ({groq_tpm}) → qwen3.8-27b",
        )
        return _finalize(model, reason, est_tokens, has_tools, ar_ratio, t0)

    if MEDIUM_CTX_THRESHOLD <= est_tokens <= LARGE_CTX_THRESHOLD:
        model, reason = _select_healthy_model(
            "gemini-3.5-flash", f"medium_ctx ({est_tokens}t) → gemini-3.5-flash"
        )
        return _finalize(model, reason, est_tokens, has_tools, ar_ratio, t0)

    # ── Fallback ──────────────────────────────────────────────
    model, reason = _select_healthy_model(
        "gemini-3.5-flash-lite",
        f"default_fallback (tokens={est_tokens}, groq_tpm={groq_tpm})",
    )
    return _finalize(model, reason, est_tokens, has_tools, ar_ratio, t0)


def _finalize(
    model: str,
    reason: str,
    est_tokens: int,
    has_tools: bool,
    ar_ratio: float,
    t0: float,
) -> tuple[str, str, int]:
    decision_ms = (time.monotonic() - t0) * 1000
    row_id = log_routing_decision(
        requested="mdd-auto",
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

def get_failover(
    model: str,
    exclude: set[str] | None = None,
    has_tools: bool = False,
    est_tokens: int = 0,
) -> str | None:
    """Returns the first healthy cross-provider fallback, respecting tool-calling and TPM size gates."""
    skip = set(exclude or set()) | {model}
    skip_groq = est_tokens > GROQ_TPM_SAFE_LIMIT

    def _eligible(cand: str) -> bool:
        if cand in skip or not is_model_available(cand):
            return False
        if has_tools and cand not in TOOL_CAPABLE_MODELS:
            return False
        if skip_groq and cand in _GROQ_LOW_TPM_MODELS:
            return False
        return True

    nxt = FAILOVER_CHAIN.get(model)
    visited = {model}
    while nxt and nxt not in visited:
        if _eligible(nxt):
            return nxt
        visited.add(nxt)
        nxt = FAILOVER_CHAIN.get(nxt)

    for cand in CROSS_PROVIDER_FALLBACKS:
        if _eligible(cand):
            return cand
    return pick_healthy_fallback(exclude=skip)


# ─────────────────────── إحصاءات الداشبورد ───────────────────────

def get_routing_stats() -> dict:
    """إحصاءات موجزة + حالة Circuit Breakers ومتوسط TTFT لكل نموذج."""
    now_mono = time.monotonic()
    model_health = []
    open_circuits = 0

    for m_id, h in sorted(_health_registry.items()):
        # تحديث تلقائي للعرض إذا انتهت فترة التبريد
        state = h.state
        cooldown_rem = 0
        if state == "OPEN":
            rem = CB_COOLDOWN_SEC - (now_mono - h.opened_at)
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
        conn = _get_routing_db()
        since_24h = int(time.time()) - 86400

        total = conn.execute(
            "SELECT COUNT(*) FROM routing_log WHERE ts >= ?", (since_24h,)
        ).fetchone()[0]

        failovers = conn.execute(
            "SELECT COUNT(*) FROM routing_log WHERE ts >= ? AND outcome='failover'",
            (since_24h,),
        ).fetchone()[0]

        avg_ms = conn.execute(
            "SELECT AVG(decision_ms) FROM routing_log WHERE ts >= ?", (since_24h,)
        ).fetchone()[0]

        last = conn.execute(
            """SELECT resolved, reason, decision_ms, ts
               FROM routing_log ORDER BY id DESC LIMIT 1"""
        ).fetchone()

        top_models = conn.execute(
            """SELECT resolved, COUNT(*) as cnt
               FROM routing_log WHERE ts >= ?
               GROUP BY resolved ORDER BY cnt DESC LIMIT 5""",
            (since_24h,),
        ).fetchall()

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
