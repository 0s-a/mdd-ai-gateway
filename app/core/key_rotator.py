"""
Per-Provider Round-Robin Key Rotator & Per-Key Circuit Breaker.
Caches active channels in memory (10s TTL + instant invalidation on edits)
and rotates keys across `channel_type` for balanced quota utilization.
"""

import logging
import time
from dataclasses import dataclass

from app.core.database import get_connection

log = logging.getLogger("key_rotator")

_KEY_COOLDOWN_TRANSIENT = 45.0
_KEY_COOLDOWN_429_BASE = 120.0
_KEY_COOLDOWN_429_MAX = 600.0
_KEY_COOLDOWN_AUTH = 300.0
_CACHE_TTL = 10.0


@dataclass
class _KeyHealth:
    cooldown_until: float = 0.0
    failures: int = 0
    last_code: int | None = None


_key_health: dict[int, _KeyHealth] = {}
_rr_by_type: dict[int, int] = {}
_channels_cache: list[dict] = []
_channels_cache_ts: float = 0.0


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


def mark_key_failure(channel_id: int, status_code: int) -> None:
    kh = _key_health.setdefault(channel_id, _KeyHealth())
    kh.failures += 1
    kh.last_code = status_code
    if status_code in (401, 403):
        cooldown = _KEY_COOLDOWN_AUTH
    elif status_code == 429:
        cooldown = min(_KEY_COOLDOWN_429_MAX, _KEY_COOLDOWN_429_BASE * kh.failures)
    else:
        cooldown = _KEY_COOLDOWN_TRANSIENT
    kh.cooldown_until = time.monotonic() + cooldown
    log.warning(
        "[KeyRotator] Channel #%d isolated for %ds (status=%d, failures=%d)",
        channel_id, int(cooldown), status_code, kh.failures,
    )


def get_channels_for_model(model_id: str) -> list[dict]:
    """
    Returns active channels supporting `model_id`, rotated per `channel_type`
    with healthy keys prioritized before cooled-down keys.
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

    healthy = [c for c in rotated if is_key_healthy(c["id"])]
    cooled = [c for c in rotated if not is_key_healthy(c["id"])]
    return healthy + cooled


def get_healthy_channels_for_model(model_id: str, limit: int = 3) -> list[dict]:
    """Returns up to `limit` healthy channels for `model_id`, or 1 fallback if all cooled."""
    ordered = get_channels_for_model(model_id)
    if not ordered:
        return []
    healthy = [c for c in ordered if is_key_healthy(c["id"])]
    return healthy[:limit] if healthy else ordered[:1]


def list_active_model_ids() -> list[str]:
    seen: set[str] = set()
    for c in _load_active_channels():
        seen.update(c["models_set"])
    return sorted(seen)
