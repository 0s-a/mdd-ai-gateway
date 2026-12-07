"""
Adaptive Engine: Thread-Safe Per-Channel AIMD Concurrency Limiter +
Thompson Sampling + EWMA TTFT + Power of Two Choices (P2C) Load Balancing.
"""

import logging
import random
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass

log = logging.getLogger("adaptive_engine")

_INIT_CONCURRENCY = 2.0
_MIN_CONCURRENCY = 1.0
_MAX_CONCURRENCY = 3.0
_AIMD_ADD = 0.25
_AIMD_MULT_DECREASE = 0.50
_EWMA_ALPHA = 0.25
_MAX_ARMS = 512


@dataclass
class _ChannelAIMD:
    limit: float = _INIT_CONCURRENCY
    in_flight: int = 0
    ewma_ttft_ms: float | None = None
    last_updated: float = 0.0


@dataclass
class _ArmStats:
    alpha: float = 2.0
    beta: float = 1.0


_lock = threading.Lock()
_aimd_by_channel: dict[int, _ChannelAIMD] = {}
_aimd_by_cm: dict[tuple[int, str], _ChannelAIMD] = {}
_arms: OrderedDict[tuple[str, int], _ArmStats] = OrderedDict()


def _get_aimd_unlocked(channel_id: int) -> _ChannelAIMD:
    if channel_id not in _aimd_by_channel:
        _aimd_by_channel[channel_id] = _ChannelAIMD(last_updated=time.monotonic())
    return _aimd_by_channel[channel_id]


def _get_cm_aimd_unlocked(channel_id: int, model: str) -> _ChannelAIMD:
    key = (channel_id, model)
    if key not in _aimd_by_cm:
        _aimd_by_cm[key] = _ChannelAIMD(last_updated=time.monotonic())
    return _aimd_by_cm[key]


def _update_aimd_metrics_unlocked(st: _ChannelAIMD, channel_id: int, model: str, status_code: int, ttft_ms: float | None) -> None:
    if status_code == 200:
        st.limit = min(_MAX_CONCURRENCY, st.limit + _AIMD_ADD)
        if ttft_ms is not None and ttft_ms > 0:
            if st.ewma_ttft_ms is None:
                st.ewma_ttft_ms = round(ttft_ms, 1)
            else:
                st.ewma_ttft_ms = round(
                    (_EWMA_ALPHA * ttft_ms) + ((1.0 - _EWMA_ALPHA) * st.ewma_ttft_ms),
                    1,
                )
    elif status_code == 429 or status_code >= 500:
        old_lim = st.limit
        st.limit = max(_MIN_CONCURRENCY, st.limit * _AIMD_MULT_DECREASE)
        if int(old_lim) != int(st.limit):
            log.info("[AIMD] Channel #%d (%s) concurrency %.1f -> %.1f (status=%d)", channel_id, model, old_lim, st.limit, status_code)


def has_concurrency_capacity(channel_id: int, model: str | None = None) -> bool:
    with _lock:
        st = _get_cm_aimd_unlocked(channel_id, model) if model else _get_aimd_unlocked(channel_id)
        return st.in_flight < max(1, int(st.limit))


def try_acquire_channel(channel_id: int, model: str | None = None) -> bool:
    """Atomically checks capacity and increments in_flight if available."""
    now = time.monotonic()
    with _lock:
        if model:
            cm_st = _get_cm_aimd_unlocked(channel_id, model)
            if cm_st.in_flight >= max(1, int(cm_st.limit)):
                return False
            cm_st.in_flight += 1
            cm_st.last_updated = now
            ch_st = _get_aimd_unlocked(channel_id)
            ch_st.in_flight += 1
            ch_st.last_updated = now
            return True
        st = _get_aimd_unlocked(channel_id)
        if st.in_flight >= max(1, int(st.limit)):
            return False
        st.in_flight += 1
        st.last_updated = now
        return True


def acquire_channel(channel_id: int, model: str | None = None) -> None:
    now = time.monotonic()
    with _lock:
        ch_st = _get_aimd_unlocked(channel_id)
        ch_st.in_flight += 1
        ch_st.last_updated = now
        if model:
            cm_st = _get_cm_aimd_unlocked(channel_id, model)
            cm_st.in_flight += 1
            cm_st.last_updated = now


def cancel_channel(channel_id: int, model: str | None = None) -> None:
    """Decrements in_flight for a cancelled attempt without mutating AIMD limit or Thompson stats."""
    now = time.monotonic()
    with _lock:
        ch_st = _get_aimd_unlocked(channel_id)
        ch_st.in_flight = max(0, ch_st.in_flight - 1)
        ch_st.last_updated = now
        if model and (channel_id, model) in _aimd_by_cm:
            cm_st = _aimd_by_cm[(channel_id, model)]
            cm_st.in_flight = max(0, cm_st.in_flight - 1)
            cm_st.last_updated = now


def release_channel(
    channel_id: int,
    model: str,
    status_code: int,
    ttft_ms: float | None = None,
) -> None:
    now = time.monotonic()
    with _lock:
        ch_st = _get_aimd_unlocked(channel_id)
        ch_st.in_flight = max(0, ch_st.in_flight - 1)
        ch_st.last_updated = now

        cm_st = _aimd_by_cm.get((channel_id, model)) if model else None
        if cm_st is not None:
            cm_st.in_flight = max(0, cm_st.in_flight - 1)
            cm_st.last_updated = now
            _update_aimd_metrics_unlocked(cm_st, channel_id, model, status_code, ttft_ms)
        else:
            _update_aimd_metrics_unlocked(ch_st, channel_id, model or "*", status_code, ttft_ms)

        key = (model, channel_id)
        arm = _arms.get(key)
        if arm is None:
            arm = _ArmStats()
            _arms[key] = arm
        else:
            _arms.move_to_end(key)

        if status_code == 200:
            arm.alpha += 1.0
        elif status_code in (429, 500, 502, 503, 504):
            arm.beta += 1.0
        if (arm.alpha + arm.beta) > 60.0:
            arm.alpha = max(1.0, arm.alpha * 0.85)
            arm.beta = max(1.0, arm.beta * 0.85)

        while len(_arms) > _MAX_ARMS:
            _arms.popitem(last=False)


def get_channel_ewma_ttft_sec(channel_id: int, model: str | None = None) -> float:
    with _lock:
        if model:
            cm_st = _aimd_by_cm.get((channel_id, model))
            if cm_st and cm_st.ewma_ttft_ms:
                return cm_st.ewma_ttft_ms / 1000.0
        st = _aimd_by_channel.get(channel_id)
        if st and st.ewma_ttft_ms:
            return st.ewma_ttft_ms / 1000.0
    return 2.5


def _channel_score_unlocked(model: str, ch: dict) -> float:
    cid = ch["id"]
    arm = _arms.get((model, cid))
    sample = random.betavariate(arm.alpha, arm.beta) if arm else random.betavariate(2.0, 1.0)
    st = _aimd_by_cm.get((cid, model)) or _get_aimd_unlocked(cid)
    ttft_penalty = min(0.25, (st.ewma_ttft_ms or 1500.0) / 20000.0)
    cap_bonus = 0.15 if st.in_flight < max(1, int(st.limit)) else -0.40
    # Mild in-memory RPD headroom preference when remaining_rpd and rpd_limit are known
    headroom_bonus = 0.0
    m_lim = (ch.get("model_limits") or {}).get(model) or {}
    rpd_lim = m_lim.get("rpd_limit") or ch.get("rpd_limit")
    if rpd_lim and rpd_lim > 0:
        from app.core import quota_tracker
        rem_rpd = quota_tracker.get_cached_remaining_rpd(cid, model, quota_scope=ch.get("quota_scope")) if hasattr(quota_tracker, "get_cached_remaining_rpd") else None
        if rem_rpd is not None:
            headroom_bonus = max(0.0, min(0.08, (float(rem_rpd) / float(rpd_lim)) * 0.08))
    return sample + cap_bonus + headroom_bonus - ttft_penalty


def rank_channels_thompson(model: str, channels: list[dict]) -> list[dict]:
    """
    Ranks healthy channels using Power of Two Choices (P2C) for the primary pick
    plus Thompson Sampling + EWMA TTFT + AIMD capacity to avoid hot-key crowding.
    """
    if len(channels) <= 1:
        return channels

    with _lock:
        scored = [(ch, _channel_score_unlocked(model, ch)) for ch in channels]
        scored.sort(key=lambda item: item[1], reverse=True)
        ranked = [item[0] for item in scored]

        # Power of Two Choices (P2C): pick 2 random candidates from top half to diffuse bursts
        if len(ranked) >= 3:
            pool_slice = ranked[: max(2, len(ranked) // 2 + 1)]
            a, b = random.sample(pool_slice, 2)
            sa = _channel_score_unlocked(model, a)
            sb = _channel_score_unlocked(model, b)
            winner = a if sa >= sb else b
            ranked = [winner] + [c for c in ranked if c["id"] != winner["id"]]
        return ranked


def get_adaptive_snapshot() -> dict:
    with _lock:
        return {
            "aimd_channels": {
                cid: {
                    "concurrency_limit": round(st.limit, 2),
                    "in_flight": st.in_flight,
                    "ewma_ttft_ms": st.ewma_ttft_ms,
                }
                for cid, st in sorted(_aimd_by_channel.items())
            },
            "aimd_channel_models": {
                f"{cid}:{mid}": {
                    "concurrency_limit": round(st.limit, 2),
                    "in_flight": st.in_flight,
                    "ewma_ttft_ms": st.ewma_ttft_ms,
                }
                for (cid, mid), st in sorted(_aimd_by_cm.items())
            },
            "tracked_arms": len(_arms),
        }
