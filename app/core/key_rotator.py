"""
Per-Provider Round-Robin Key Rotator & Per-Key Circuit Breaker.
Caches active channels in memory (10s TTL + instant invalidation on edits)
and rotates keys across `channel_type` for balanced quota utilization.
"""

import logging
import random
import time
import uuid
from collections import deque
from dataclasses import dataclass

from app.core.database import get_connection

log = logging.getLogger("key_rotator")

_KEY_COOLDOWN_TRANSIENT = 30.0
_KEY_COOLDOWN_429_BASE = 30.0
_KEY_COOLDOWN_429_MAX = 240.0
_KEY_COOLDOWN_AUTH = 300.0
_CACHE_TTL = 10.0
_PROACTIVE_RPM_RATIO = 0.60
_STICKY_COOL_RPM_CAP = 4
_VIP_RESERVED_COUNT = 3
_PACING_INTERVAL_SEC = 1.5


@dataclass
class _KeyHealth:
    cooldown_until: float = 0.0
    failures: int = 0
    last_code: int | None = None


@dataclass
class _QuotaLease:
    channel_id: int
    est_tokens: int
    expires_at: float


_key_health: dict[int, _KeyHealth] = {}
_rr_by_type: dict[int, int] = {}
_channels_cache: list[dict] = []
_channels_cache_ts: float = 0.0
_active_leases: dict[str, _QuotaLease] = {}
_sliding_rpm: dict[int, deque[float]] = {}
_sliding_tpm: dict[int, deque[tuple[float, int]]] = {}
_last_used_ts: dict[int, float] = {}


def invalidate_cache() -> None:
    global _channels_cache_ts
    _channels_cache_ts = 0.0


def _load_active_channels() -> list[dict]:
    global _channels_cache, _channels_cache_ts
    now = time.monotonic()
    if _channels_cache and (now - _channels_cache_ts) < _CACHE_TTL:
        return _channels_cache

    conn = get_connection()
    rows = conn.execute(
        """SELECT id, name, type, key, base_url, models, priority, weight, rpm_limit, rpd_limit
           FROM channels
           WHERE status = 1
           ORDER BY priority DESC, id ASC"""
    ).fetchall()
    conn.close()

    parsed = []
    for cid, name, ctype, key, base_url, models_str, prio, weight, rpm, rpd in rows:
        models_set = {m.strip() for m in (models_str or "").split(",") if m.strip()}
        if key:
            parsed.append({
                "id": cid,
                "name": name,
                "type": ctype,
                "key": key.strip(),
                "base_url": (base_url or "").strip(),
                "models_set": models_set,
                "priority": prio,
                "weight": weight,
                "rpm_limit": rpm,
                "rpd_limit": rpd,
            })

    _channels_cache = parsed
    _channels_cache_ts = now
    return parsed


def is_key_healthy(channel_id: int) -> bool:
    kh = _key_health.get(channel_id)
    if not kh:
        return True
    return time.monotonic() >= kh.cooldown_until


def mark_key_success(channel_id: int) -> None:
    if channel_id in _key_health:
        _key_health[channel_id] = _KeyHealth()


def mark_key_failure(
    channel_id: int,
    status_code: int,
    retry_after_sec: float | None = None,
) -> None:
    kh = _key_health.setdefault(channel_id, _KeyHealth())
    kh.failures += 1
    kh.last_code = status_code
    if retry_after_sec is not None and retry_after_sec > 0:
        cooldown = max(5.0, min(3600.0, float(retry_after_sec)))
    elif status_code in (401, 403):
        cooldown = _KEY_COOLDOWN_AUTH
    elif status_code == 429:
        cooldown = min(_KEY_COOLDOWN_429_MAX, _KEY_COOLDOWN_429_BASE * (3 ** max(0, kh.failures - 1)))
    else:
        cooldown = _KEY_COOLDOWN_TRANSIENT
    # Apply ±20% jitter to prevent thundering herd on recovery
    cooldown = max(5.0, cooldown * random.uniform(0.8, 1.2))
    kh.cooldown_until = time.monotonic() + cooldown
    log.warning(
        "[KeyRotator] Channel #%d isolated for %ds (status=%d, failures=%d)",
        channel_id, int(cooldown), status_code, kh.failures,
    )


def _prune_sliding_and_leases(now: float) -> None:
    expired = [lid for lid, lease in _active_leases.items() if now >= lease.expires_at]
    for lid in expired:
        _active_leases.pop(lid, None)
    cutoff = now - 60.0
    for dq in _sliding_rpm.values():
        while dq and dq[0] < cutoff:
            dq.popleft()
    for dq in _sliding_tpm.values():
        while dq and dq[0][0] < cutoff:
            dq.popleft()


def reserve_channel_quota(channel_id: int, est_tokens: int = 1000, ttl_sec: float = 120.0) -> str:
    """Reserve phase of Reserve-Commit-Expire: tracks in-flight RPM/TPM leases."""
    now = time.monotonic()
    _prune_sliding_and_leases(now)
    _last_used_ts[channel_id] = now
    lease_id = uuid.uuid4().hex
    _active_leases[lease_id] = _QuotaLease(
        channel_id=channel_id,
        est_tokens=max(1, int(est_tokens)),
        expires_at=now + ttl_sec,
    )
    _sliding_rpm.setdefault(channel_id, deque()).append(now)
    return lease_id


def commit_channel_quota(lease_id: str, actual_tokens: int = 0) -> None:
    """Commit phase: reconciles actual token usage and releases the in-flight lease."""
    lease = _active_leases.pop(lease_id, None)
    if not lease:
        return
    if actual_tokens > 0:
        _sliding_tpm.setdefault(lease.channel_id, deque()).append((time.monotonic(), int(actual_tokens)))


def release_channel_quota(lease_id: str) -> None:
    """Expire/release phase on error before completion."""
    _active_leases.pop(lease_id, None)


def _in_flight_rpm(channel_id: int) -> int:
    now = time.monotonic()
    _prune_sliding_and_leases(now)
    mem_rpm = len(_sliding_rpm.get(channel_id, ()))
    active = sum(1 for l in _active_leases.values() if l.channel_id == channel_id)
    return max(mem_rpm, active)


def _quota_usage_map() -> tuple[dict[int, int], dict[int, int], dict[int, int]]:
    """Returns (rpm_used_map, gemini_rpd_used_map, utc_rpd_used_map) from SQLite."""
    from datetime import datetime, timedelta, timezone
    now_utc = datetime.now(timezone.utc)
    g_start = now_utc.replace(hour=8, minute=0, second=0, microsecond=0)
    if now_utc < g_start:
        g_start -= timedelta(days=1)
    u_start = now_utc.replace(hour=0, minute=0, second=0, microsecond=0)
    now_ts = int(now_utc.timestamp())

    conn = get_connection()
    cur = conn.cursor()
    rpm_map = dict(cur.execute("SELECT channel_id, COUNT(*) FROM logs WHERE created_at >= ? GROUP BY channel_id", (now_ts - 60,)).fetchall())
    g_map = dict(cur.execute("SELECT channel_id, COUNT(*) FROM logs WHERE created_at >= ? GROUP BY channel_id", (int(g_start.timestamp()),)).fetchall())
    u_map = dict(cur.execute("SELECT channel_id, COUNT(*) FROM logs WHERE created_at >= ? GROUP BY channel_id", (int(u_start.timestamp()),)).fetchall())
    conn.close()
    return rpm_map, g_map, u_map


def _has_quota(ch: dict, rpm_map: dict, g_map: dict, u_map: dict) -> bool:
    cid = ch["id"]
    rpm_lim = ch.get("rpm_limit") or 15
    proactive_cap = max(1, int(rpm_lim * _PROACTIVE_RPM_RATIO)) if rpm_lim > 5 else rpm_lim
    effective_rpm = max(rpm_map.get(cid, 0), _in_flight_rpm(cid))
    if effective_rpm >= proactive_cap:
        return False
    used_day = g_map.get(cid, 0) if ch.get("type") == 24 else u_map.get(cid, 0)
    return used_day < (ch.get("rpd_limit") or 1500)


def _apply_soft_pool_order(channels: list[dict], pool_mode: str) -> list[dict]:
    """Soft Pool Reservation: reserves first N Gemini channels for VIP while allowing VIP to borrow."""
    if not channels or channels[0].get("type") != 24 or len(channels) <= 4:
        return channels
    by_id = sorted(channels, key=lambda c: c["id"])
    vip_ids = {c["id"] for c in by_id[:_VIP_RESERVED_COUNT]}
    vip_ch = [c for c in channels if c["id"] in vip_ids]
    bg_ch = [c for c in channels if c["id"] not in vip_ids]
    if pool_mode == "background":
        return bg_ch + vip_ch
    return vip_ch + bg_ch


def get_channels_for_model(model_id: str, pool_mode: str = "vip") -> list[dict]:
    """
    Returns active channels supporting `model_id`, rotated per `channel_type`
    with soft pool reservation, proactive RPM/RPD checks, and health ordering.
    """
    all_ch = _load_active_channels()
    matched = [c for c in all_ch if model_id in c["models_set"]]
    if not matched:
        return []

    # Rotate per provider channel_type for fair distribution across keys
    ctype = matched[0]["type"]
    idx = _rr_by_type.get(ctype, 0) % len(matched)
    _rr_by_type[ctype] = (idx + 1) % len(matched)
    rotated = matched[idx:] + matched[:idx]
    pooled = _apply_soft_pool_order(rotated, pool_mode)

    rpm_map, g_map, u_map = _quota_usage_map()
    within_quota = [c for c in pooled if is_key_healthy(c["id"]) and _has_quota(c, rpm_map, g_map, u_map)]
    over_quota = [c for c in pooled if is_key_healthy(c["id"]) and not _has_quota(c, rpm_map, g_map, u_map)]
    cooled = [c for c in pooled if not is_key_healthy(c["id"])]
    return within_quota + over_quota + cooled


def get_healthy_channels_for_model(
    model_id: str,
    limit: int = 3,
    pool_mode: str = "vip",
    preferred_channel_id: int | None = None,
) -> list[dict]:
    """Returns up to `limit` healthy channels for `model_id`, ranked by Thompson/EWMA + sticky affinity."""
    from app.core import adaptive_engine

    ordered = get_channels_for_model(model_id, pool_mode=pool_mode)
    if not ordered:
        return []
    healthy = [c for c in ordered if is_key_healthy(c["id"])]
    if healthy:
        now = time.monotonic()
        cool = [c for c in healthy if (now - _last_used_ts.get(c["id"], 0.0)) >= _PACING_INTERVAL_SEC]
        hot = [c for c in healthy if (now - _last_used_ts.get(c["id"], 0.0)) < _PACING_INTERVAL_SEC]
        ranked_cool = adaptive_engine.rank_channels_thompson(model_id, cool) if cool else []
        ranked_hot = adaptive_engine.rank_channels_thompson(model_id, hot) if hot else []
        candidates = ranked_cool + ranked_hot
    else:
        candidates = ordered[:1]
    if preferred_channel_id is not None and _in_flight_rpm(preferred_channel_id) < _STICKY_COOL_RPM_CAP:
        pref = [c for c in candidates if c["id"] == preferred_channel_id]
        if pref:
            candidates = pref + [c for c in candidates if c["id"] != preferred_channel_id]
    return candidates[:limit]


def get_key_health_snapshot() -> dict[int, dict]:
    """Returns live cooldown remaining seconds and last error code per channel_id."""
    now = time.monotonic()
    snap: dict[int, dict] = {}
    for cid, kh in _key_health.items():
        rem = max(0, int(round(kh.cooldown_until - now)))
        if rem > 0 or kh.failures > 0:
            snap[cid] = {
                "healthy": rem == 0,
                "cooldown_rem_sec": rem,
                "failures": kh.failures,
                "last_code": kh.last_code,
            }
    return snap


def list_active_model_ids() -> list[str]:
    seen: set[str] = set()
    for c in _load_active_channels():
        seen.update(c["models_set"])
    return sorted(seen)
