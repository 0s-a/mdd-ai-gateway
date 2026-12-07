"""
Unified Quota & Usage Tracking Engine (Quota Layer).

Sits directly above the Foundation Layer (`providers.py`, `registry.py`,
`channel_model_limits`, `quota_runtime_state`) and enforces:
  1. Per-scope isolation: `(channel_id, '*')` for per_channel pools (OpenRouter)
     and `(channel_id, model_id)` for per_model providers (Gemini, Groq).
  2. Pre-flight gates: entitlement, runtime state/cooldowns, ITPM, RPM, RPD, TPM, TPD.
  3. Reserve-Commit-Expire leases in memory + persistent `quota_runtime_state`.
  4. Live header ingestion (`x-ratelimit-*`, `retry-after`) & error-driven limit learning.
"""

from __future__ import annotations

import logging
import random
import time
import uuid
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from app.core import database, providers, settings_store

log = logging.getLogger("quota_tracker")

_COOLDOWN_MINUTE_BASE = 30.0
_COOLDOWN_MINUTE_MAX = 240.0
_COOLDOWN_CONGESTION_SEC = 35.0
_COOLDOWN_TRANSIENT_SEC = 30.0
_COOLDOWN_AUTH_SEC = 300.0
_DEFAULT_SAFETY_RATIO = 0.80


@dataclass
class ScopeRuntimeState:
    """In-memory mirror of a `quota_runtime_state` row for `(channel_id, scope_key)`."""

    channel_id: int
    model_id: str
    state: str = "OK"
    blocked_until: float | None = None
    remaining_rpm: int | None = None
    remaining_rpd: int | None = None
    remaining_tpm: int | None = None
    remaining_tpd: int | None = None
    consecutive_failures: int = 0
    last_header_ts: int | None = None
    provider_reset_at: str | None = None
    last_error_class: str | None = None
    last_reason: str = ""
    updated_at: int = 0


@dataclass
class QuotaLease:
    """Active in-flight request/token lease."""

    channel_id: int
    model_id: str
    scope_key: str
    provider_type: int
    est_tokens: int
    expires_at: float
    started_mono: float = 0.0


_runtime_states: dict[tuple[int, str], ScopeRuntimeState] = {}
_sliding_rpm: dict[tuple[int, str], deque[float]] = {}
_sliding_tpm: dict[tuple[int, str], deque[tuple[float, int]]] = {}
_active_leases: dict[str, QuotaLease] = {}
_last_used_ts: dict[int, float] = {}
_last_rpd_header_mono: dict[tuple[int, str], float] = {}
_known_header_limits: dict[tuple[int, str], tuple[int | None, int | None, int | None]] = {}
_hydrated_db_path: str | None = None


def _current_db_key() -> str:
    return str(Path(database.MDD_DB_PATH).resolve())


def _ensure_hydrated() -> None:
    db_key = _current_db_key()
    if _hydrated_db_path != db_key:
        hydrate_from_db()


def clear_memory_state() -> int:
    """Clears in-memory runtime states, sliding windows, and leases (used for resets/tests)."""
    count = len(_runtime_states)
    _runtime_states.clear()
    _sliding_rpm.clear()
    _sliding_tpm.clear()
    _active_leases.clear()
    _last_used_ts.clear()
    _last_rpd_header_mono.clear()
    _known_header_limits.clear()
    return count


def get_safety_ratio() -> float:
    raw = settings_store.get_setting("quota_safety_ratio")
    try:
        val = float(raw if raw is not None else _DEFAULT_SAFETY_RATIO)
    except Exception:
        val = _DEFAULT_SAFETY_RATIO
    return max(0.10, min(1.0, val))


def _resolve_quota_scope(channel: dict | int | None, quota_scope: str | None = None) -> tuple[int, str]:
    if isinstance(channel, dict):
        ptype = int(channel.get("type") or 0)
        q_scope = quota_scope or channel.get("quota_scope")
    else:
        ptype = int(channel or 0)
        q_scope = quota_scope
    if not q_scope:
        spec = providers.get_provider(ptype)
        q_scope = spec.quota_scope if spec else "per_model"
    return ptype, q_scope


def scope_key_for_usage(
    provider_type: int,
    model_id: str | None,
    quota_scope: str | None = None,
) -> str:
    """Returns '*' for per_channel pools (OpenRouter) or concrete model_id for per_model."""
    _, q_scope = _resolve_quota_scope(provider_type, quota_scope)
    if q_scope == "per_channel" or not model_id:
        return "*"
    return model_id


def scope_key_for_error(
    provider_type: int,
    model_id: str | None,
    error_class: str,
    quota_scope: str | None = None,
) -> str:
    """Determines whether an error isolates the whole channel ('*') or only `(cid, model_id)`."""
    if error_class == "AUTH_FAILED":
        return "*"
    _, q_scope = _resolve_quota_scope(provider_type, quota_scope)
    if q_scope == "per_channel" and error_class == "DAILY_EXHAUSTED":
        return "*"
    return model_id or "*"


def _persist_runtime_state(st: ScopeRuntimeState) -> None:
    conn = None
    try:
        conn = database.get_connection()
        conn.execute(
            """INSERT INTO quota_runtime_state (
                   channel_id, model_id, state, blocked_until,
                   remaining_rpm, remaining_rpd, remaining_tpm, remaining_tpd,
                   consecutive_failures, last_header_ts, provider_reset_at,
                   last_error_class, last_reason, updated_at
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(channel_id, model_id) DO UPDATE SET
                   state = excluded.state,
                   blocked_until = excluded.blocked_until,
                   remaining_rpm = excluded.remaining_rpm,
                   remaining_rpd = excluded.remaining_rpd,
                   remaining_tpm = excluded.remaining_tpm,
                   remaining_tpd = excluded.remaining_tpd,
                   consecutive_failures = excluded.consecutive_failures,
                   last_header_ts = excluded.last_header_ts,
                   provider_reset_at = excluded.provider_reset_at,
                   last_error_class = excluded.last_error_class,
                   last_reason = excluded.last_reason,
                   updated_at = excluded.updated_at""",
            (
                st.channel_id,
                st.model_id,
                st.state,
                int(st.blocked_until) if st.blocked_until is not None else None,
                st.remaining_rpm,
                st.remaining_rpd,
                st.remaining_tpm,
                st.remaining_tpd,
                st.consecutive_failures,
                st.last_header_ts,
                st.provider_reset_at,
                st.last_error_class,
                st.last_reason[:300],
                st.updated_at or int(time.time()),
            ),
        )
        conn.commit()
    except Exception as exc:
        log.debug("Persist quota_runtime_state failed: %s", exc)
    finally:
        if conn is not None:
            conn.close()


def _learn_channel_model_limit(
    channel_id: int,
    model_id: str,
    *,
    entitlement: str | None = None,
    rpm_limit: int | None = None,
    rpd_limit: int | None = None,
    tpm_limit: int | None = None,
    itpm_limit: int | None = None,
    otpm_limit: int | None = None,
    tpd_limit: int | None = None,
    max_output_cap: int | None = None,
    limit_source: str = "error_learned",
    evidence_note: str = "",
) -> None:
    """Updates `channel_model_limits` while strictly preserving `limit_source = 'manual'` rows."""
    now_ts = int(time.time())
    conn = None
    try:
        conn = database.get_connection()
        conn.execute(
            """INSERT INTO channel_model_limits (
                   channel_id, model_id, entitlement,
                   rpm_limit, rpd_limit, tpm_limit, itpm_limit, otpm_limit, tpd_limit,
                   max_output_cap, limit_source, evidence_note, verified_at
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(channel_id, model_id) DO UPDATE SET
                   entitlement = CASE
                       WHEN channel_model_limits.limit_source = 'manual' THEN channel_model_limits.entitlement
                       ELSE COALESCE(excluded.entitlement, channel_model_limits.entitlement)
                   END,
                   rpm_limit = CASE
                       WHEN channel_model_limits.limit_source = 'manual' THEN channel_model_limits.rpm_limit
                       ELSE COALESCE(excluded.rpm_limit, channel_model_limits.rpm_limit)
                   END,
                   rpd_limit = CASE
                       WHEN channel_model_limits.limit_source = 'manual' THEN channel_model_limits.rpd_limit
                       ELSE COALESCE(excluded.rpd_limit, channel_model_limits.rpd_limit)
                   END,
                   tpm_limit = CASE
                       WHEN channel_model_limits.limit_source = 'manual' THEN channel_model_limits.tpm_limit
                       ELSE COALESCE(excluded.tpm_limit, channel_model_limits.tpm_limit)
                   END,
                   itpm_limit = CASE
                       WHEN channel_model_limits.limit_source = 'manual' THEN channel_model_limits.itpm_limit
                       ELSE COALESCE(excluded.itpm_limit, channel_model_limits.itpm_limit)
                   END,
                   otpm_limit = CASE
                       WHEN channel_model_limits.limit_source = 'manual' THEN channel_model_limits.otpm_limit
                       ELSE COALESCE(excluded.otpm_limit, channel_model_limits.otpm_limit)
                   END,
                   tpd_limit = CASE
                       WHEN channel_model_limits.limit_source = 'manual' THEN channel_model_limits.tpd_limit
                       ELSE COALESCE(excluded.tpd_limit, channel_model_limits.tpd_limit)
                   END,
                   max_output_cap = CASE
                       WHEN channel_model_limits.limit_source = 'manual' THEN channel_model_limits.max_output_cap
                       ELSE COALESCE(excluded.max_output_cap, channel_model_limits.max_output_cap)
                   END,
                   limit_source = CASE
                       WHEN channel_model_limits.limit_source = 'manual' THEN 'manual'
                       ELSE excluded.limit_source
                   END,
                   evidence_note = CASE
                       WHEN channel_model_limits.limit_source = 'manual' THEN channel_model_limits.evidence_note
                       WHEN excluded.evidence_note != '' THEN excluded.evidence_note
                       ELSE channel_model_limits.evidence_note
                   END,
                   verified_at = excluded.verified_at""",
            (
                channel_id,
                model_id,
                entitlement or "verified",
                rpm_limit,
                rpd_limit,
                tpm_limit,
                itpm_limit,
                otpm_limit,
                tpd_limit,
                max_output_cap,
                limit_source,
                evidence_note[:280],
                now_ts,
            ),
        )
        conn.commit()
        from app.core import key_rotator
        key_rotator.invalidate_cache()
    except Exception as exc:
        log.debug("Failed to learn channel limit (%s, %s): %s", channel_id, model_id, exc)
    finally:
        if conn is not None:
            conn.close()


def _row_to_runtime_state(row) -> ScopeRuntimeState:
    return ScopeRuntimeState(
        channel_id=int(row[0]),
        model_id=str(row[1]),
        state=str(row[2] or "OK"),
        blocked_until=float(row[3]) if row[3] is not None else None,
        remaining_rpm=row[4],
        remaining_rpd=row[5],
        remaining_tpm=row[6],
        remaining_tpd=row[7],
        consecutive_failures=int(row[8] or 0),
        last_header_ts=row[9],
        provider_reset_at=row[10],
        last_error_class=row[11],
        last_reason=row[12] or "",
        updated_at=int(row[13] or 0),
    )


def _fetch_runtime_rows() -> list[tuple] | None:
    conn = None
    try:
        conn = database.get_connection()
        return conn.execute(
            """SELECT channel_id, model_id, state, blocked_until,
                      remaining_rpm, remaining_rpd, remaining_tpm, remaining_tpd,
                      consecutive_failures, last_header_ts, provider_reset_at,
                      last_error_class, last_reason, updated_at
               FROM quota_runtime_state"""
        ).fetchall()
    except Exception as exc:
        log.debug("Load quota_runtime_state skipped: %s", exc)
        return None
    finally:
        if conn is not None:
            conn.close()


def sync_runtime_states_from_db() -> int:
    """Refreshes `_runtime_states` from SQLite without clearing in-memory sliding windows/leases."""
    global _hydrated_db_path
    _hydrated_db_path = _current_db_key()
    rows = _fetch_runtime_rows()
    if rows is None:
        return 0
    for row in rows:
        st = _row_to_runtime_state(row)
        _runtime_states[(st.channel_id, st.model_id)] = st
    rollover_expired_states()
    return len(rows)


def hydrate_from_db(force: bool = False) -> int:
    """Loads persisted `quota_runtime_state` rows into memory and rolls over expired blocks."""
    global _hydrated_db_path
    db_key = _current_db_key()
    if not force and _hydrated_db_path == db_key:
        return len(_runtime_states)

    clear_memory_state()
    _hydrated_db_path = db_key
    rows = _fetch_runtime_rows()
    if rows is None:
        return 0
    for row in rows:
        st = _row_to_runtime_state(row)
        _runtime_states[(st.channel_id, st.model_id)] = st
    rollover_expired_states()
    return len(_runtime_states)


def rollover_expired_states(now_unix: float | None = None) -> int:
    """Transitions any state whose `blocked_until` has elapsed back to 'OK'."""
    _ensure_hydrated()
    now_u = float(now_unix if now_unix is not None else time.time())
    rolled = 0
    for st in list(_runtime_states.values()):
        if st.state in ("COOLDOWN_MINUTE", "EXHAUSTED_DAILY", "AUTH_FAILED") and (
            st.blocked_until is not None and now_u >= st.blocked_until
        ):
            was_daily = st.state == "EXHAUSTED_DAILY"
            st.state = "OK"
            st.blocked_until = None
            st.consecutive_failures = 0
            st.remaining_rpm = None
            st.remaining_tpm = None
            if was_daily:
                st.remaining_rpd = None
                st.remaining_tpd = None
                st.last_header_ts = None
            st.last_reason = "Window expired / auto-rolled over"
            st.updated_at = int(now_u)
            _persist_runtime_state(st)
            rolled += 1
    return rolled


def _prune_sliding(now_mono: float) -> None:
    expired = [lid for lid, lease in _active_leases.items() if now_mono >= lease.expires_at]
    for lid in expired:
        _active_leases.pop(lid, None)

    cutoff = now_mono - 60.0
    for dq in _sliding_rpm.values():
        while dq and dq[0] < cutoff:
            dq.popleft()
    for dq in _sliding_tpm.values():
        while dq and dq[0][0] < cutoff:
            dq.popleft()


def _in_flight_for_scope(channel_id: int, scope_key: str) -> tuple[int, int]:
    """Returns (effective_rpm_60s, active_tpm_and_inflight_tokens) for `(channel_id, scope_key)`."""
    now_mono = time.monotonic()
    _prune_sliding(now_mono)
    mem_rpm = len(_sliding_rpm.get((channel_id, scope_key), ()))
    active_leases = [
        l for l in _active_leases.values() if l.channel_id == channel_id and l.scope_key == scope_key
    ]
    mem_tpm = sum(toks for _, toks in _sliding_tpm.get((channel_id, scope_key), ()))
    inflight_tpm = sum(l.est_tokens for l in active_leases)
    return max(mem_rpm, len(active_leases)), mem_tpm + inflight_tpm


def in_flight_channel_rpm(channel_id: int) -> int:
    """Returns total active + last-60s RPM across all scopes on `channel_id`."""
    now_mono = time.monotonic()
    _prune_sliding(now_mono)
    mem_rpm = sum(len(dq) for (cid, _), dq in _sliding_rpm.items() if cid == channel_id)
    active = sum(1 for l in _active_leases.values() if l.channel_id == channel_id)
    return max(mem_rpm, active)


def last_used_monotonic(channel_id: int) -> float:
    return _last_used_ts.get(channel_id, 0.0)


def get_cached_remaining_rpd(
    channel_id: int,
    model_id: str,
    quota_scope: str | None = None,
) -> int | None:
    """Returns cached remaining_rpd from memory if already hydrated, avoiding DB I/O."""
    scope_key = scope_key_for_usage(channel_id, model_id, quota_scope=quota_scope)
    st = _runtime_states.get((channel_id, scope_key))
    if st is not None and st.remaining_rpd is not None:
        return st.remaining_rpd
    if scope_key != "*":
        pool_st = _runtime_states.get((channel_id, "*"))
        if pool_st is not None and pool_st.remaining_rpd is not None:
            return pool_st.remaining_rpd
    return None


def fetch_usage_snapshot() -> dict:
    """
    Loads 60-second and daily (provider-timezone-aware) request & token usage
    per `(channel_id, model_id)` and channel totals from `logs`.
    """
    g_start_ts, _, _ = providers.get_provider_reset_window(24)
    u_start_ts, _, _ = providers.get_provider_reset_window(1)
    min_cutoff = int(time.time()) - 60

    rpm_by_cm: dict[tuple[int, str], int] = {}
    rpm_by_ch: dict[int, int] = {}
    g_req_by_cm: dict[tuple[int, str], int] = {}
    g_tok_by_cm: dict[tuple[int, str], int] = {}
    u_req_by_cm: dict[tuple[int, str], int] = {}
    u_tok_by_cm: dict[tuple[int, str], int] = {}
    g_req_by_ch: dict[int, int] = {}
    g_tok_by_ch: dict[int, int] = {}
    u_req_by_ch: dict[int, int] = {}
    u_tok_by_ch: dict[int, int] = {}

    conn = None
    try:
        conn = database.get_connection()
        cur = conn.cursor()
        for cid, mid, cnt in cur.execute(
            "SELECT channel_id, model_name, COUNT(*) FROM logs WHERE created_at >= ? GROUP BY channel_id, model_name",
            (min_cutoff,),
        ).fetchall():
            if cid is None:
                continue
            rpm_by_cm[(cid, mid)] = cnt
            rpm_by_ch[cid] = rpm_by_ch.get(cid, 0) + cnt

        for cid, mid, cnt, toks in cur.execute(
            "SELECT channel_id, model_name, COUNT(*), COALESCE(SUM(prompt_tokens + completion_tokens), 0) "
            "FROM logs WHERE created_at >= ? GROUP BY channel_id, model_name",
            (g_start_ts,),
        ).fetchall():
            if cid is None:
                continue
            g_req_by_cm[(cid, mid)] = cnt
            g_tok_by_cm[(cid, mid)] = toks
            g_req_by_ch[cid] = g_req_by_ch.get(cid, 0) + cnt
            g_tok_by_ch[cid] = g_tok_by_ch.get(cid, 0) + toks

        for cid, mid, cnt, toks in cur.execute(
            "SELECT channel_id, model_name, COUNT(*), COALESCE(SUM(prompt_tokens + completion_tokens), 0) "
            "FROM logs WHERE created_at >= ? GROUP BY channel_id, model_name",
            (u_start_ts,),
        ).fetchall():
            if cid is None:
                continue
            u_req_by_cm[(cid, mid)] = cnt
            u_tok_by_cm[(cid, mid)] = toks
            u_req_by_ch[cid] = u_req_by_ch.get(cid, 0) + cnt
            u_tok_by_ch[cid] = u_tok_by_ch.get(cid, 0) + toks

    except Exception as exc:
        log.debug("fetch_usage_snapshot failed: %s", exc)
    finally:
        if conn is not None:
            conn.close()

    return {
        "g_start_ts": g_start_ts,
        "u_start_ts": u_start_ts,
        "rpm_by_cm": rpm_by_cm,
        "rpm_by_ch": rpm_by_ch,
        "g_req_by_cm": g_req_by_cm,
        "g_tok_by_cm": g_tok_by_cm,
        "u_req_by_cm": u_req_by_cm,
        "u_tok_by_cm": u_tok_by_cm,
        "g_req_by_ch": g_req_by_ch,
        "g_tok_by_ch": g_tok_by_ch,
        "u_req_by_ch": u_req_by_ch,
        "u_tok_by_ch": u_tok_by_ch,
    }


def _is_state_blocking(st: ScopeRuntimeState | None, now_unix: float) -> bool:
    if not st or st.state == "OK":
        return False
    if st.state == "QUOTA_ZERO":
        return True
    if st.blocked_until is None:
        return True
    return now_unix < st.blocked_until


def is_scope_healthy(
    channel_id: int,
    model_id: str | None = None,
    now_unix: float | None = None,
) -> bool:
    """Returns True iff neither channel-wide (`*`) nor model-specific state is currently blocked."""
    _ensure_hydrated()
    now_u = float(now_unix if now_unix is not None else time.time())
    rollover_expired_states(now_unix=now_u)
    if _is_state_blocking(_runtime_states.get((channel_id, "*")), now_u):
        return False
    if model_id and model_id != "*" and _is_state_blocking(_runtime_states.get((channel_id, model_id)), now_u):
        return False
    return True


def can_use_channel_model(
    channel: dict,
    model_id: str,
    est_input_tokens: int = 0,
    usage_snap: dict | None = None,
) -> tuple[bool, str]:
    """
    Full pre-flight eligibility & quota check for `(channel, model_id)`.
    Returns `(allowed, reason_code)`.
    """
    _ensure_hydrated()
    now_u = time.time()
    rollover_expired_states(now_unix=now_u)

    cid = int(channel["id"])
    ptype, q_scope = _resolve_quota_scope(channel)

    ch_st = _runtime_states.get((cid, "*"))
    if _is_state_blocking(ch_st, now_u):
        return False, f"channel_{ch_st.state.lower()}"

    mod_st = _runtime_states.get((cid, model_id))
    if _is_state_blocking(mod_st, now_u):
        return False, f"model_{mod_st.state.lower()}"

    model_limits_map = channel.get("model_limits") or {}
    if model_limits_map and model_id not in model_limits_map:
        return False, "model_not_verified"
    mlim = model_limits_map.get(model_id) or {}
    if mlim.get("entitlement") and mlim["entitlement"] != "verified":
        return False, f"entitlement_{mlim['entitlement']}"

    usage = usage_snap if usage_snap is not None else fetch_usage_snapshot()
    scope_key = scope_key_for_usage(ptype, model_id, q_scope)
    scope_st = _runtime_states.get((cid, scope_key))
    cycle_start = usage["g_start_ts"] if ptype == 24 else usage["u_start_ts"]
    safety = get_safety_ratio()

    itpm_lim = mlim.get("itpm_limit")
    if itpm_lim and est_input_tokens > int(itpm_lim):
        return False, "itpm_exceeded"

    tpm_lim = mlim.get("tpm_limit")
    if tpm_lim and est_input_tokens > int(tpm_lim):
        return False, "tpm_input_exceeded"

    mem_rpm, mem_and_inflight_tpm = _in_flight_for_scope(cid, scope_key)

    if tpm_lim:
        safe_tpm_cap = max(1, int(int(tpm_lim) * safety))
        if (mem_and_inflight_tpm + max(0, int(est_input_tokens))) > safe_tpm_cap:
            return False, "tpm_window_cap"
        if scope_st and scope_st.remaining_tpm is not None and scope_st.last_header_ts:
            if (now_u - scope_st.last_header_ts) < 60.0 and scope_st.remaining_tpm <= max(0, int(est_input_tokens)):
                if scope_st.blocked_until is None or now_u < scope_st.blocked_until:
                    return False, "tpm_live_header_exhausted"

    rpm_lim = mlim.get("rpm_limit") or channel.get("rpm_limit")
    if rpm_lim:
        rpm_val = int(rpm_lim)
        safe_rpm = max(1, int(rpm_val * safety)) if rpm_val > 5 else rpm_val
        logs_rpm = usage["rpm_by_ch"].get(cid, 0) if scope_key == "*" else usage["rpm_by_cm"].get((cid, model_id), 0)
        if max(logs_rpm, mem_rpm) >= safe_rpm:
            return False, "rpm_cap"

    rpd_lim = mlim.get("rpd_limit") or channel.get("rpd_limit")
    used_rpd = (
        (usage["g_req_by_ch"].get(cid, 0) if ptype == 24 else usage["u_req_by_ch"].get(cid, 0))
        if scope_key == "*"
        else (usage["g_req_by_cm"].get((cid, model_id), 0) if ptype == 24 else usage["u_req_by_cm"].get((cid, model_id), 0))
    )
    if scope_st and scope_st.remaining_rpd is not None and scope_st.last_header_ts and scope_st.last_header_ts >= cycle_start:
        if scope_st.remaining_rpd <= 0:
            return False, "rpd_exhausted_live"
    if rpd_lim and used_rpd >= int(rpd_lim):
        return False, "rpd_exhausted"

    tpd_lim = mlim.get("tpd_limit")
    if tpd_lim:
        used_tpd = (
            (usage["g_tok_by_ch"].get(cid, 0) if ptype == 24 else usage["u_tok_by_ch"].get(cid, 0))
            if scope_key == "*"
            else (usage["g_tok_by_cm"].get((cid, model_id), 0) if ptype == 24 else usage["u_tok_by_cm"].get((cid, model_id), 0))
        )
        if used_tpd >= int(tpd_lim):
            return False, "tpd_exhausted"
        if scope_st and scope_st.remaining_tpd is not None and scope_st.last_header_ts and scope_st.last_header_ts >= cycle_start:
            if scope_st.remaining_tpd <= 0:
                return False, "tpd_exhausted_live"

    return True, "ok"


def get_model_output_cap(channel: dict, model_id: str) -> int | None:
    mlim = (channel.get("model_limits") or {}).get(model_id) or {}
    cap = mlim.get("max_output_cap")
    return int(cap) if cap else None


def reserve_quota(
    channel_id: int,
    est_tokens: int = 1000,
    ttl_sec: float = 120.0,
    model_id: str | None = None,
    quota_scope: str | None = None,
    provider_type: int = 0,
) -> str:
    """Reserves an RPM + TPM lease on the proper `(channel_id, scope_key)`."""
    _ensure_hydrated()
    now_mono = time.monotonic()
    _prune_sliding(now_mono)
    scope_key = scope_key_for_usage(provider_type, model_id, quota_scope)
    _last_used_ts[channel_id] = now_mono
    lease_id = uuid.uuid4().hex
    _active_leases[lease_id] = QuotaLease(
        channel_id=channel_id,
        model_id=model_id or "*",
        scope_key=scope_key,
        provider_type=provider_type,
        est_tokens=max(1, int(est_tokens or 1)),
        expires_at=now_mono + ttl_sec,
        started_mono=now_mono,
    )
    _sliding_rpm.setdefault((channel_id, scope_key), deque()).append(now_mono)
    return lease_id


def commit_quota(lease_id: str, actual_tokens: int = 0) -> None:
    """Commits actual tokens into 60s window and optimistically decrements remaining_rpd when no live RPD header arrived for this request."""
    lease = _active_leases.pop(lease_id, None)
    if not lease:
        return
    now_mono = time.monotonic()
    toks = int(actual_tokens or 0)
    if toks > 0:
        _sliding_tpm.setdefault((lease.channel_id, lease.scope_key), deque()).append((now_mono, toks))

    st = _runtime_states.get((lease.channel_id, lease.scope_key))
    hdr_mono = _last_rpd_header_mono.get((lease.channel_id, lease.scope_key), 0.0)
    got_live_rpd_for_this_req = hdr_mono > lease.started_mono
    if st and st.remaining_rpd is not None and st.remaining_rpd > 0 and not got_live_rpd_for_this_req:
        st.remaining_rpd = max(0, st.remaining_rpd - 1)
        if st.remaining_tpd is not None and toks > 0:
            st.remaining_tpd = max(0, st.remaining_tpd - toks)
        st.updated_at = int(time.time())
        _persist_runtime_state(st)


def release_quota(lease_id: str) -> None:
    _active_leases.pop(lease_id, None)


def record_response_headers(
    channel_id: int,
    provider_type: int,
    model_id: str | None,
    headers,
    quota_scope: str | None = None,
) -> dict:
    """Parses provider rate-limit headers into `quota_runtime_state` and `channel_model_limits`."""
    _ensure_hydrated()
    parsed = providers.parse_rate_limit_headers(provider_type, headers)
    if not parsed:
        return {}

    now_u = int(time.time())
    scope_key = scope_key_for_usage(provider_type, model_id, quota_scope)
    _, next_reset_ts, _ = providers.get_provider_reset_window(provider_type)
    reset_iso = datetime.fromtimestamp(next_reset_ts, tz=timezone.utc).isoformat()

    st = _runtime_states.get((channel_id, scope_key)) or ScopeRuntimeState(
        channel_id=channel_id, model_id=scope_key
    )
    st.last_header_ts = now_u
    st.provider_reset_at = reset_iso
    if "remaining_rpm" in parsed:
        st.remaining_rpm = int(parsed["remaining_rpm"])
    if "remaining_rpd" in parsed:
        st.remaining_rpd = int(parsed["remaining_rpd"])
        _last_rpd_header_mono[(channel_id, scope_key)] = time.monotonic()
        if st.remaining_rpd <= 0:
            st.state = "EXHAUSTED_DAILY"
            rst_req = parsed.get("reset_requests_sec")
            st.blocked_until = float(now_u + rst_req) if rst_req else float(next_reset_ts)
            st.last_reason = "Exhausted RPD via live header"
    if "remaining_tpm" in parsed:
        st.remaining_tpm = int(parsed["remaining_tpm"])
    st.updated_at = now_u
    _runtime_states[(channel_id, scope_key)] = st
    _persist_runtime_state(st)

    hdr_tuple = (parsed.get("rpm_limit"), parsed.get("rpd_limit"), parsed.get("tpm_limit"))
    if any(v is not None for v in hdr_tuple) and _known_header_limits.get((channel_id, scope_key)) != hdr_tuple:
        _known_header_limits[(channel_id, scope_key)] = hdr_tuple
        _learn_channel_model_limit(
            channel_id,
            scope_key,
            rpm_limit=hdr_tuple[0],
            rpd_limit=hdr_tuple[1],
            tpm_limit=hdr_tuple[2],
            limit_source="live_header",
            evidence_note=f"Live header synced: {parsed}",
        )
    return parsed


def record_success(
    channel_id: int,
    model_id: str | None = None,
    quota_scope: str | None = None,
    provider_type: int = 0,
) -> None:
    """Clears transient/cooldown error state on the succeeded scope."""
    _ensure_hydrated()
    now_u = int(time.time())
    targets = ["*"]
    if model_id and model_id != "*":
        targets.append(model_id)
    for sk in targets:
        st = _runtime_states.get((channel_id, sk))
        if st and (st.state != "OK" or st.consecutive_failures > 0):
            if st.state == "QUOTA_ZERO":
                continue
            if sk == "*" and st.state == "EXHAUSTED_DAILY":
                continue
            st.state = "OK"
            st.blocked_until = None
            st.consecutive_failures = 0
            st.last_error_class = None
            st.last_reason = "Recovered via successful request"
            st.updated_at = now_u
            _persist_runtime_state(st)


def record_error(
    channel_id: int,
    provider_type: int,
    model_id: str | None,
    status_code: int,
    body: bytes | str = b"",
    headers=None,
    quota_scope: str | None = None,
    retry_after_sec: float | None = None,
) -> dict:
    """
    Classifies an upstream failure, isolates ONLY the appropriate `(channel_id, scope_key)`,
    learns any numeric limit in `channel_model_limits`, and persists to `quota_runtime_state`.
    """
    _ensure_hydrated()
    parsed_hdrs = record_response_headers(
        channel_id, provider_type, model_id, headers, quota_scope=quota_scope
    ) if headers else {}

    eff_retry_after = retry_after_sec if retry_after_sec is not None else parsed_hdrs.get("retry_after_sec")
    classified = providers.classify_upstream_error(provider_type, status_code, body)
    err_cls = classified["error_class"]
    metric = classified.get("metric")
    lim_val = classified.get("limit_value")
    summary = classified.get("summary", "")

    now_u = int(time.time())
    scope_key = scope_key_for_error(provider_type, model_id, err_cls, quota_scope=quota_scope)
    _, next_reset_ts, _ = providers.get_provider_reset_window(provider_type)
    reset_iso = datetime.fromtimestamp(next_reset_ts, tz=timezone.utc).isoformat()

    # Non-punitive / payload-specific errors
    if err_cls == "BAD_REQUEST":
        return {**classified, "scope_key": scope_key, "state": "OK", "blocked_until": None}

    if err_cls == "REQUIRES_TOOLS":
        return {**classified, "scope_key": scope_key, "state": "OK", "blocked_until": None}

    if err_cls == "PAYLOAD_TOO_LARGE":
        if metric in ("itpm", "otpm", "tpm") and lim_val is not None and model_id:
            kwargs = {f"{metric}_limit": int(lim_val)}
            if metric == "otpm" and int(lim_val) > 0:
                kwargs["max_output_cap"] = max(128, int(int(lim_val) * 0.95))
            _learn_channel_model_limit(
                channel_id,
                model_id,
                **kwargs,
                limit_source="error_learned",
                evidence_note=f"Learned {metric.upper()}={lim_val} from HTTP {status_code}",
            )
        return {**classified, "scope_key": scope_key, "state": "OK", "blocked_until": None}

    # Punitive or quota exhaustion errors
    st = _runtime_states.get((channel_id, scope_key)) or ScopeRuntimeState(
        channel_id=channel_id, model_id=scope_key
    )
    st.last_error_class = err_cls
    st.last_reason = summary[:250] or f"HTTP {status_code} ({err_cls})"
    st.provider_reset_at = reset_iso
    st.updated_at = now_u

    if err_cls == "AUTH_FAILED":
        st.state = "AUTH_FAILED"
        st.consecutive_failures += 1
        st.blocked_until = float(now_u + _COOLDOWN_AUTH_SEC)

    elif err_cls == "QUOTA_ZERO":
        st.state = "QUOTA_ZERO"
        st.blocked_until = None
        if model_id:
            _learn_channel_model_limit(
                channel_id,
                model_id,
                entitlement="quota_zero",
                rpd_limit=0,
                limit_source="error_learned",
                evidence_note=f"Zero quota (HTTP {status_code}): {summary[:140]}",
            )

    elif err_cls == "DEPRECATED_MODEL":
        st.state = "QUOTA_ZERO"
        st.blocked_until = None
        if model_id:
            _learn_channel_model_limit(
                channel_id,
                model_id,
                entitlement="deprecated",
                limit_source="error_learned",
                evidence_note=f"Deprecated/404: {summary[:140]}",
            )

    elif err_cls == "DAILY_EXHAUSTED":
        st.state = "EXHAUSTED_DAILY"
        st.remaining_rpd = 0
        st.last_header_ts = now_u
        st.blocked_until = float(next_reset_ts)
        if lim_val is not None and int(lim_val) > 0:
            _learn_channel_model_limit(
                channel_id,
                scope_key,
                rpd_limit=int(lim_val),
                limit_source="error_learned",
                evidence_note=f"Learned RPD={lim_val} from 429: {summary[:140]}",
            )

    elif err_cls == "UPSTREAM_CONGESTION":
        st.state = "COOLDOWN_MINUTE"
        cd = float(eff_retry_after) if (eff_retry_after and eff_retry_after > 0) else _COOLDOWN_CONGESTION_SEC
        cd = max(5.0, min(120.0, cd * random.uniform(0.8, 1.2)))
        st.blocked_until = float(now_u + cd)

    elif err_cls == "MINUTE_LIMIT":
        st.state = "COOLDOWN_MINUTE"
        st.consecutive_failures += 1
        if eff_retry_after is not None and eff_retry_after > 0:
            cd = max(5.0, min(3600.0, float(eff_retry_after)))
        else:
            cd = min(_COOLDOWN_MINUTE_MAX, _COOLDOWN_MINUTE_BASE * (3 ** max(0, st.consecutive_failures - 1)))
        cd = max(5.0, cd * random.uniform(0.8, 1.2))
        st.blocked_until = float(now_u + cd)
        if metric in ("rpm", "tpm", "itpm", "otpm") and lim_val is not None and model_id:
            _learn_channel_model_limit(
                channel_id,
                model_id,
                **{f"{metric}_limit": int(lim_val)},
                limit_source="error_learned",
                evidence_note=f"Learned {metric.upper()}={lim_val} from 429",
            )

    else:
        st.state = "COOLDOWN_MINUTE"
        st.consecutive_failures += 1
        cd = max(5.0, _COOLDOWN_TRANSIENT_SEC * random.uniform(0.8, 1.2))
        st.blocked_until = float(now_u + cd)

    _runtime_states[(channel_id, scope_key)] = st
    _persist_runtime_state(st)
    log.warning(
        "[QuotaTracker] Isolated (%d, %s) state=%s class=%s reason=%s",
        channel_id,
        scope_key,
        st.state,
        err_cls,
        st.last_reason[:120],
    )
    return {
        **classified,
        "scope_key": scope_key,
        "state": st.state,
        "blocked_until": st.blocked_until,
    }


def get_health_snapshot(now_unix: float | None = None) -> dict[int, dict]:
    """Channel-level summary view for `/api/adaptive` & monitor UI, plus `models` sub-map."""
    _ensure_hydrated()
    now_u = float(now_unix if now_unix is not None else time.time())
    rollover_expired_states(now_unix=now_u)
    out: dict[int, dict] = {}
    for (cid, sk), st in _runtime_states.items():
        if st.state == "OK" and st.consecutive_failures == 0:
            continue
        rem = max(0, int(round((st.blocked_until or 0.0) - now_u))) if st.blocked_until else 0
        if sk == "*":
            entry = out.setdefault(cid, {"healthy": True, "cooldown_rem_sec": 0, "failures": 0, "last_code": None, "models": {}})
            entry["healthy"] = not _is_state_blocking(st, now_u)
            entry["cooldown_rem_sec"] = rem
            entry["failures"] = st.consecutive_failures
            entry["state"] = st.state
            entry["last_error_class"] = st.last_error_class
            if st.last_error_class == "AUTH_FAILED":
                entry["last_code"] = 401
            elif st.last_error_class in ("DAILY_EXHAUSTED", "MINUTE_LIMIT", "QUOTA_ZERO"):
                entry["last_code"] = 429
        else:
            entry = out.setdefault(cid, {"healthy": True, "cooldown_rem_sec": 0, "failures": 0, "last_code": None, "models": {}})
            entry["models"][sk] = {
                "state": st.state,
                "cooldown_rem_sec": rem,
                "failures": st.consecutive_failures,
                "last_error_class": st.last_error_class,
                "last_reason": st.last_reason,
            }
            if _is_state_blocking(st, now_u) and entry["cooldown_rem_sec"] == 0:
                entry["failures"] = max(entry["failures"], st.consecutive_failures)
                if entry["last_code"] is None:
                    entry["last_code"] = 429
    return out


def list_near_expiry_blocks(within_sec: int = 20, now_unix: float | None = None) -> list[dict]:
    """Returns `COOLDOWN_MINUTE` entries expiring soon (never `EXHAUSTED_DAILY` or `QUOTA_ZERO`)."""
    _ensure_hydrated()
    now_u = float(now_unix if now_unix is not None else time.time())
    items = []
    for (cid, sk), st in _runtime_states.items():
        if st.state != "COOLDOWN_MINUTE" or st.blocked_until is None:
            continue
        rem = st.blocked_until - now_u
        if 0 < rem <= within_sec:
            items.append({"channel_id": cid, "scope_key": sk, "cooldown_rem_sec": round(rem, 1)})
    return items


def reset_runtime_states(
    channel_id: int | None = None,
    model_id: str | None = None,
    include_daily: bool = False,
) -> int:
    """Clears blocked runtime states manually while preserving QUOTA_ZERO unless daily/all requested."""
    _ensure_hydrated()
    now_u = int(time.time())
    cleared = 0
    for (cid, sk), st in list(_runtime_states.items()):
        if channel_id is not None and cid != channel_id:
            continue
        if model_id is not None and sk != model_id:
            continue
        if st.state == "QUOTA_ZERO":
            continue
        if st.state == "EXHAUSTED_DAILY" and not include_daily:
            continue
        if st.state != "OK" or st.consecutive_failures > 0:
            st.state = "OK"
            st.blocked_until = None
            st.consecutive_failures = 0
            st.last_error_class = None
            if include_daily:
                st.remaining_rpd = None
                st.remaining_tpd = None
            st.last_reason = "Manual reset"
            st.updated_at = now_u
            _persist_runtime_state(st)
            cleared += 1
    return cleared


def get_quota_matrix() -> dict:
    """
    Returns full live `(provider -> channel -> model)` quota matrix combining
    `channels`, `channel_model_limits`, `quota_runtime_state`, and `logs`.
    """
    _ensure_hydrated()
    now_u = time.time()
    rollover_expired_states(now_unix=now_u)
    usage = fetch_usage_snapshot()

    conn = database.get_connection()
    channels = conn.execute(
        """SELECT id, name, type, status, tier, account_group, owner_label,
                  quota_scope, reset_timezone, priority
           FROM channels ORDER BY type ASC, id ASC"""
    ).fetchall()
    limits = conn.execute(
        """SELECT cml.channel_id, cml.model_id, cml.entitlement,
                  cml.rpm_limit, cml.rpd_limit, cml.tpm_limit,
                  cml.itpm_limit, cml.otpm_limit, cml.tpd_limit,
                  cml.max_output_cap, cml.limit_source, cml.evidence_note,
                  COALESCE(mc.endpoint_kind, 'chat')
           FROM channel_model_limits cml
           LEFT JOIN models_catalog mc ON mc.model_id = cml.model_id
           ORDER BY cml.channel_id ASC, cml.model_id ASC"""
    ).fetchall()
    conn.close()

    lim_by_ch: dict[int, list[dict]] = {}
    for row in limits:
        cid, mid, ent, rpm, rpd, tpm, itpm, otpm, tpd, out_cap, src, note, ep_kind = row
        lim_by_ch.setdefault(cid, []).append({
            "model_id": mid,
            "entitlement": ent,
            "rpm_limit": rpm,
            "rpd_limit": rpd,
            "tpm_limit": tpm,
            "itpm_limit": itpm,
            "otpm_limit": otpm,
            "tpd_limit": tpd,
            "max_output_cap": out_cap,
            "limit_source": src,
            "evidence_note": note,
            "endpoint_kind": ep_kind,
        })

    channels_out = []
    for cid, name, ctype, status, tier, acct_group, owner_label, q_scope, r_tz, prio in channels:
        cycle_start = usage["g_start_ts"] if ctype == 24 else usage["u_start_ts"]
        rows = lim_by_ch.get(cid, [])
        ch_st = _runtime_states.get((cid, "*"))
        pool_entry = next((r for r in rows if r["model_id"] == "*"), None)

        pool_summary = None
        if q_scope == "per_channel" or pool_entry or ch_st:
            rpd_lim = (pool_entry or {}).get("rpd_limit")
            used_ch = usage["g_req_by_ch"].get(cid, 0) if ctype == 24 else usage["u_req_by_ch"].get(cid, 0)
            live_rem = (
                ch_st.remaining_rpd
                if (ch_st and ch_st.remaining_rpd is not None and ch_st.last_header_ts and ch_st.last_header_ts >= cycle_start)
                else None
            )
            rem_rpd = live_rem if live_rem is not None else (max(0, int(rpd_lim) - used_ch) if rpd_lim is not None else None)
            pool_summary = {
                "state": ch_st.state if ch_st else "OK",
                "blocked_until": ch_st.blocked_until if ch_st else None,
                "rpm_limit": (pool_entry or {}).get("rpm_limit"),
                "rpd_limit": rpd_lim,
                "used_today": max(used_ch, int(rpd_lim) - rem_rpd) if (rpd_lim is not None and rem_rpd is not None) else used_ch,
                "remaining_rpd": rem_rpd,
                "limit_source": (pool_entry or {}).get("limit_source", "auth_key"),
                "last_reason": ch_st.last_reason if ch_st else "",
                "provider_reset_at": ch_st.provider_reset_at if ch_st else None,
            }

        models_out = []
        for r in rows:
            mid = r["model_id"]
            if mid == "*":
                continue
            sk = scope_key_for_usage(ctype, mid, q_scope)
            mod_st = _runtime_states.get((cid, mid))
            scope_st = _runtime_states.get((cid, sk))
            used_rpd = (
                usage["g_req_by_ch"].get(cid, 0) if (ctype == 24 and sk == "*")
                else usage["u_req_by_ch"].get(cid, 0) if sk == "*"
                else usage["g_req_by_cm"].get((cid, mid), 0) if ctype == 24
                else usage["u_req_by_cm"].get((cid, mid), 0)
            )
            used_tpd = usage["u_tok_by_ch"].get(cid, 0) if sk == "*" else usage["u_tok_by_cm"].get((cid, mid), 0)
            eff_rpd_lim = r["rpd_limit"] if r["rpd_limit"] is not None else ((pool_entry or {}).get("rpd_limit"))
            live_rem = (
                scope_st.remaining_rpd
                if (scope_st and scope_st.remaining_rpd is not None and scope_st.last_header_ts and scope_st.last_header_ts >= cycle_start)
                else None
            )
            rem_rpd = (
                live_rem
                if live_rem is not None
                else (max(0, int(eff_rpd_lim) - used_rpd) if eff_rpd_lim is not None else None)
            )
            mem_rpm, mem_tpm = _in_flight_for_scope(cid, sk)
            eff_state = (
                ch_st.state if _is_state_blocking(ch_st, now_u)
                else mod_st.state if _is_state_blocking(mod_st, now_u)
                else "OK"
            )
            models_out.append({
                "model_id": mid,
                "endpoint_kind": r["endpoint_kind"],
                "entitlement": r["entitlement"],
                "state": eff_state,
                "blocked_until": (mod_st.blocked_until if (mod_st and _is_state_blocking(mod_st, now_u)) else (ch_st.blocked_until if (ch_st and _is_state_blocking(ch_st, now_u)) else None)),
                "rpm_limit": r["rpm_limit"] if r["rpm_limit"] is not None else (pool_entry or {}).get("rpm_limit"),
                "rpd_limit": eff_rpd_lim,
                "tpm_limit": r["tpm_limit"],
                "itpm_limit": r["itpm_limit"],
                "otpm_limit": r["otpm_limit"],
                "tpd_limit": r["tpd_limit"],
                "max_output_cap": r["max_output_cap"],
                "used_rpm_60s": mem_rpm,
                "used_tpm_60s": mem_tpm,
                "used_rpd_today": used_rpd,
                "remaining_rpd": rem_rpd,
                "used_tpd_today": used_tpd,
                "remaining_tpm": scope_st.remaining_tpm if (scope_st and scope_st.last_header_ts and (now_u - scope_st.last_header_ts) < 60.0) else None,
                "limit_source": r["limit_source"],
                "last_reason": (mod_st.last_reason if mod_st else (ch_st.last_reason if ch_st else "")),
            })

        channels_out.append({
            "id": cid,
            "name": name,
            "type": ctype,
            "provider_name": providers.get_provider_name(ctype),
            "status": "Active" if status == 1 else "Disabled",
            "tier": tier,
            "account_group": acct_group,
            "owner_label": owner_label,
            "quota_scope": q_scope,
            "reset_timezone": r_tz,
            "priority": prio,
            "pool_state": pool_summary,
            "models": models_out,
        })

    return {
        "generated_at": int(now_u),
        "safety_ratio": get_safety_ratio(),
        "channels": channels_out,
    }
