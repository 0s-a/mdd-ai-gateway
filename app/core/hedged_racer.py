"""
Staggered First-Chunk Hedged Racer with 10% Hedge Budget.
Waits for adaptive TTFT deadline before launching a speculative backup channel,
commits only on the first non-empty SSE data chunk, and cancels the loser.
"""

import asyncio
import logging
import time
from collections import deque

from app.core import adaptive_engine, key_rotator, upstream_client

log = logging.getLogger("hedged_racer")

_HEDGE_BUDGET_RATIO = 0.08
_WINDOW_SEC = 60.0
_MIN_DEADLINE_SEC = 6.0
_MAX_DEADLINE_SEC = 10.0

_total_vip_ts: deque[float] = deque()
_hedged_ts: deque[float] = deque()


def _prune(now: float) -> None:
    cutoff = now - _WINDOW_SEC
    while _total_vip_ts and _total_vip_ts[0] < cutoff:
        _total_vip_ts.popleft()
    while _hedged_ts and _hedged_ts[0] < cutoff:
        _hedged_ts.popleft()


def record_vip_request() -> None:
    now = time.monotonic()
    _prune(now)
    _total_vip_ts.append(now)


def can_hedge() -> bool:
    now = time.monotonic()
    _prune(now)
    total = len(_total_vip_ts)
    if total < 5:
        return True
    return (len(_hedged_ts) / max(1, total)) < _HEDGE_BUDGET_RATIO


def get_hedge_stats() -> dict:
    now = time.monotonic()
    _prune(now)
    total = len(_total_vip_ts)
    hedged = len(_hedged_ts)
    return {
        "vip_requests_60s": total,
        "hedged_60s": hedged,
        "hedge_ratio": round(hedged / max(1, total), 3),
        "budget_cap": _HEDGE_BUDGET_RATIO,
    }


async def _open_and_read_first_chunk(client, ch: dict, payload: dict, est_tokens: int):
    """Opens a stream, waits for HTTP 200 + first non-empty chunk, and returns (resp, first_chunk, ch, lease_id, t0)."""
    t0 = time.monotonic()
    lease_id = key_rotator.reserve_channel_quota(ch["id"], est_tokens=est_tokens)
    adaptive_engine.acquire_channel(ch["id"])
    resp = None
    try:
        resp = await upstream_client.send_stream_direct(client, ch, payload)
        if resp.status_code != 200:
            err_body = await resp.aread()
            hdrs = resp.headers
            status = resp.status_code
            await resp.aclose()
            key_rotator.release_channel_quota(lease_id)
            adaptive_engine.release_channel(ch["id"], payload["model"], status)
            return {"ok": False, "status": status, "err_body": err_body, "headers": hdrs, "ch": ch, "t0": t0}

        ait = resp.aiter_bytes()
        first_chunk = b""
        async for chunk in ait:
            if chunk and chunk.strip():
                first_chunk = chunk
                break
        if not first_chunk:
            await resp.aclose()
            key_rotator.release_channel_quota(lease_id)
            adaptive_engine.release_channel(ch["id"], payload["model"], 502)
            return {"ok": False, "status": 502, "err_body": b"Empty stream", "headers": {}, "ch": ch, "t0": t0}

        return {
            "ok": True,
            "resp": resp,
            "ait": ait,
            "first_chunk": first_chunk,
            "ch": ch,
            "lease_id": lease_id,
            "t0": t0,
        }
    except asyncio.CancelledError:
        if resp is not None:
            try:
                await resp.aclose()
            except Exception:
                pass
        key_rotator.release_channel_quota(lease_id)
        adaptive_engine.release_channel(ch["id"], payload["model"], 200)
        raise
    except Exception as exc:
        if resp is not None:
            try:
                await resp.aclose()
            except Exception:
                pass
        key_rotator.release_channel_quota(lease_id)
        adaptive_engine.release_channel(ch["id"], payload["model"], 502)
        return {"ok": False, "status": 502, "err_body": str(exc).encode(), "headers": {}, "ch": ch, "t0": t0}


async def _close_winner(res: dict) -> None:
    if res.get("ok"):
        try:
            await res["resp"].aclose()
        except Exception:
            pass
        key_rotator.release_channel_quota(res["lease_id"])
        adaptive_engine.release_channel(res["ch"]["id"], "hedged_cancel", 200)


async def race_first_chunk(client, primary_ch: dict, backup_ch: dict | None, payload: dict, est_tokens: int) -> dict:
    """
    Executes primary_ch; if it stalls past adaptive TTFT deadline and backup_ch is available
    within the 10% hedge budget, launches backup_ch and returns the first healthy stream.
    """
    record_vip_request()
    ewma_s = adaptive_engine.get_channel_ewma_ttft_sec(primary_ch["id"])
    deadline = max(_MIN_DEADLINE_SEC, min(_MAX_DEADLINE_SEC, ewma_s * 1.5))

    t_primary = asyncio.create_task(_open_and_read_first_chunk(client, primary_ch, payload, est_tokens))

    if not backup_ch or not can_hedge():
        return await t_primary

    done, _ = await asyncio.wait({t_primary}, timeout=deadline)
    if t_primary in done:
        return t_primary.result()

    # Primary stalled past adaptive TTFT deadline -> launch staggered hedge!
    _hedged_ts.append(time.monotonic())
    log.info("[HedgedRacer] Primary #%d stalled > %.1fs; hedging with #%d", primary_ch["id"], deadline, backup_ch["id"])
    t_backup = asyncio.create_task(_open_and_read_first_chunk(client, backup_ch, payload, est_tokens))

    tasks = {t_primary, t_backup}
    while tasks:
        finished, tasks = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in finished:
            res = task.result()
            if res.get("ok"):
                # Cancel remaining slower task
                for rem in tasks:
                    rem.cancel()
                    try:
                        rem_res = await rem
                        if isinstance(rem_res, dict) and rem_res.get("ok"):
                            await _close_winner(rem_res)
                    except (asyncio.CancelledError, Exception):
                        pass
                return res
        if not tasks:
            return res

    return await t_primary
