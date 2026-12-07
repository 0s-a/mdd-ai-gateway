"""
Per-Provider Round-Robin Key Rotator & Per-(Channel, Model) Quota Gate Facade.
Caches active channels & `channel_model_limits` metadata in memory (10s TTL +
instant invalidation on edits) and delegates live quota tracking/isolation to
`app.core.quota_tracker`.
"""

import logging
import time
from dataclasses import dataclass

from app.core import quota_tracker
from app.core.database import get_connection

log = logging.getLogger("key_rotator")

_CACHE_TTL = 10.0
_STICKY_COOL_RPM_CAP = 4
_VIP_RESERVED_COUNT = 3
_PACING_INTERVAL_SEC = 1.5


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
        """SELECT id, name, type, key, base_url, priority, quota_scope, reset_timezone
           FROM channels
           WHERE status = 1
           ORDER BY priority DESC, id ASC"""
    ).fetchall()
    lim_rows = conn.execute(
        """SELECT cml.channel_id, cml.model_id, cml.entitlement,
                  cml.rpm_limit, cml.rpd_limit, cml.tpm_limit,
                  cml.itpm_limit, cml.otpm_limit, cml.tpd_limit,
                  cml.max_output_cap, cml.limit_source,
                  COALESCE(mc.endpoint_kind, 'chat'), COALESCE(mc.is_alias, 0)
           FROM channel_model_limits cml
           LEFT JOIN models_catalog mc ON mc.model_id = cml.model_id
           WHERE cml.entitlement = 'verified'"""
    ).fetchall()
    conn.close()

    by_channel: dict[int, list[tuple]] = {}
    for row in lim_rows:
        by_channel.setdefault(row[0], []).append(row[1:])

    parsed = []
    for cid, name, ctype, key, base_url, prio, q_scope, r_tz in rows:
        if not key:
            continue
        entries = by_channel.get(cid, [])
        pool_row = next((e for e in entries if e[0] == "*"), None)
        chat_entries = [e for e in entries if e[0] != "*" and e[10] == "chat" and not e[11]]
        models_set = {e[0] for e in chat_entries}
        model_limits = {}
        for mid, ent, rpm, rpd, tpm, itpm, otpm, tpd, out_cap, src, _ep, _al in chat_entries:
            model_limits[mid] = {
                "entitlement": ent,
                "rpm_limit": rpm if rpm is not None else (pool_row[2] if pool_row else None),
                "rpd_limit": rpd if rpd is not None else (pool_row[3] if pool_row else None),
                "tpm_limit": tpm if tpm is not None else (pool_row[4] if pool_row else None),
                "itpm_limit": itpm,
                "otpm_limit": otpm,
                "tpd_limit": tpd,
                "max_output_cap": out_cap,
                "limit_source": src,
            }
        parsed.append({
            "id": cid,
            "name": name,
            "type": ctype,
            "key": key.strip(),
            "base_url": (base_url or "").strip(),
            "models_set": models_set,
            "model_limits": model_limits,
            "priority": prio,
            "quota_scope": q_scope,
            "reset_timezone": r_tz,
            "rpm_limit": pool_row[2] if pool_row else None,
            "rpd_limit": pool_row[3] if pool_row else None,
            "tpm_limit": pool_row[4] if pool_row else None,
        })

    _channels_cache = parsed
    _channels_cache_ts = now
    return parsed


def is_key_healthy(channel_id: int, model_id: str | None = None) -> bool:
    return quota_tracker.is_scope_healthy(channel_id, model_id=model_id)


def mark_key_success(
    channel_id: int,
    model_id: str | None = None,
    quota_scope: str | None = None,
    provider_type: int = 0,
) -> None:
    _key_health.pop(channel_id, None)
    quota_tracker.record_success(
        channel_id,
        model_id=model_id,
        quota_scope=quota_scope,
        provider_type=provider_type,
    )


def mark_key_failure(
    channel_id: int,
    status_code: int,
    retry_after_sec: float | None = None,
    *,
    model_id: str | None = None,
    body: bytes | str = b"",
    headers=None,
    provider_type: int = 0,
    quota_scope: str | None = None,
) -> dict:
    res = quota_tracker.record_error(
        channel_id,
        provider_type=provider_type,
        model_id=model_id,
        status_code=status_code,
        body=body,
        headers=headers,
        quota_scope=quota_scope,
        retry_after_sec=retry_after_sec,
    )
    kh = _key_health.setdefault(channel_id, _KeyHealth())
    kh.failures += 1
    kh.last_code = status_code
    if res.get("blocked_until"):
        rem = max(0.0, float(res["blocked_until"]) - time.time())
        kh.cooldown_until = time.monotonic() + rem
    return res


def reserve_channel_quota(
    channel_id: int,
    est_tokens: int = 1000,
    ttl_sec: float = 120.0,
    *,
    model_id: str | None = None,
    quota_scope: str | None = None,
    provider_type: int = 0,
) -> str:
    """Reserve phase of Reserve-Commit-Expire: tracks in-flight RPM/TPM leases."""
    return quota_tracker.reserve_quota(
        channel_id,
        est_tokens=est_tokens,
        ttl_sec=ttl_sec,
        model_id=model_id,
        quota_scope=quota_scope,
        provider_type=provider_type,
    )


def commit_channel_quota(lease_id: str, actual_tokens: int = 0) -> None:
    """Commit phase: reconciles actual token usage and releases the in-flight lease."""
    quota_tracker.commit_quota(lease_id, actual_tokens=actual_tokens)


def release_channel_quota(lease_id: str) -> None:
    """Expire/release phase on error before completion."""
    quota_tracker.release_quota(lease_id)


def get_model_output_cap(channel: dict, model_id: str) -> int | None:
    return quota_tracker.get_model_output_cap(channel, model_id)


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


def get_channels_for_model(
    model_id: str,
    pool_mode: str = "vip",
    est_tokens: int = 0,
) -> list[dict]:
    """
    Returns active channels supporting `model_id`, rotated per `channel_type`
    with soft pool reservation, per-(channel, model) quota gate checks, and health ordering.
    """
    all_ch = _load_active_channels()
    matched = [c for c in all_ch if model_id in c["models_set"]]
    if not matched:
        return []

    ctype = matched[0]["type"]
    idx = _rr_by_type.get(ctype, 0) % len(matched)
    _rr_by_type[ctype] = (idx + 1) % len(matched)
    rotated = matched[idx:] + matched[:idx]
    pooled = _apply_soft_pool_order(rotated, pool_mode)

    usage_snap = quota_tracker.fetch_usage_snapshot()
    within_quota: list[dict] = []
    over_quota: list[dict] = []
    cooled: list[dict] = []

    for c in pooled:
        allowed, reason = quota_tracker.can_use_channel_model(
            c, model_id, est_input_tokens=est_tokens, usage_snap=usage_snap
        )
        if allowed:
            within_quota.append(c)
        elif reason in ("itpm_exceeded", "tpm_input_exceeded"):
            # Skip channels whose hard single-request token limit rejects this payload
            continue
        elif quota_tracker.is_scope_healthy(c["id"], model_id=model_id):
            over_quota.append(c)
        elif not reason.endswith("exhausted_daily") and not reason.endswith("quota_zero"):
            cooled.append(c)

    return within_quota + over_quota + cooled


def get_healthy_channels_for_model(
    model_id: str,
    limit: int = 3,
    pool_mode: str = "vip",
    preferred_channel_id: int | None = None,
    est_tokens: int = 0,
) -> list[dict]:
    """Returns up to `limit` healthy channels for `model_id`, ranked by Thompson/EWMA + sticky affinity."""
    from app.core import adaptive_engine

    ordered = get_channels_for_model(model_id, pool_mode=pool_mode, est_tokens=est_tokens)
    if not ordered:
        return []
    healthy = [c for c in ordered if is_key_healthy(c["id"], model_id=model_id)]
    if healthy:
        now = time.monotonic()
        cool = [c for c in healthy if (now - quota_tracker.last_used_monotonic(c["id"])) >= _PACING_INTERVAL_SEC]
        hot = [c for c in healthy if (now - quota_tracker.last_used_monotonic(c["id"])) < _PACING_INTERVAL_SEC]
        ranked_cool = adaptive_engine.rank_channels_thompson(model_id, cool) if cool else []
        ranked_hot = adaptive_engine.rank_channels_thompson(model_id, hot) if hot else []
        candidates = ranked_cool + ranked_hot
    else:
        candidates = ordered[:1]
    if preferred_channel_id is not None and quota_tracker.in_flight_channel_rpm(preferred_channel_id) < _STICKY_COOL_RPM_CAP:
        pref = [c for c in candidates if c["id"] == preferred_channel_id]
        if pref:
            candidates = pref + [c for c in candidates if c["id"] != preferred_channel_id]
    return candidates[:limit]


def get_key_health_snapshot() -> dict[int, dict]:
    """Returns live cooldown remaining seconds and last error code per channel_id (and model sub-states)."""
    return quota_tracker.get_health_snapshot()


def list_active_model_ids() -> list[str]:
    seen: set[str] = set()
    for c in _load_active_channels():
        seen.update(c["models_set"])
    return sorted(seen)
