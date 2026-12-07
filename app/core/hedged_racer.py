"""
Staggered First-Chunk Hedged Racer with 10% Hedge Budget.
Waits for adaptive TTFT deadline before launching a speculative backup channel,
commits only on the first non-empty SSE data chunk, and cancels the loser.
"""

import asyncio
import logging
import time
from collections import deque

from app.core import adaptive_engine, key_rotator, stream_normalizer, upstream_client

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


async def _read_first_non_empty(ait) -> bytes:
    async for chunk in ait:
        if chunk and chunk.strip():
            return chunk
    return b""


async def _open_and_read_first_chunk(
    client,
    ch: dict,
    payload: dict,
    est_tokens: int,
    attempt_timeout: float = 45.0,
):
    """Opens a stream, waits for HTTP 200 + first non-empty chunk, and returns (resp, first_chunk, ch, lease_id, t0)."""
    t0 = time.monotonic()
    model_id = payload.get("model", "")
    lease_id = key_rotator.reserve_channel_quota(
        ch["id"],
        est_tokens=est_tokens,
        model_id=model_id,
        quota_scope=ch.get("quota_scope"),
        provider_type=ch.get("type", 0),
    )
    adaptive_engine.acquire_channel(ch["id"], model=model_id)
    cap = key_rotator.get_model_output_cap(ch, model_id)
    send_payload = payload
    if cap and cap > 0:
        send_payload = dict(payload)
        cur_max = send_payload.get("max_tokens")
        cur_mct = send_payload.get("max_completion_tokens")
        if isinstance(cur_max, int):
            send_payload["max_tokens"] = min(cur_max, cap)
        elif isinstance(cur_mct, int):
            send_payload["max_completion_tokens"] = min(cur_mct, cap)
        else:
            send_payload["max_tokens"] = cap

    resp = None
    try:
        resp = await upstream_client.send_stream_direct(client, ch, send_payload, timeout=attempt_timeout)
        if resp.status_code != 200:
            err_body = await resp.aread()
            hdrs = dict(resp.headers)
            status = resp.status_code
            await resp.aclose()
            key_rotator.release_channel_quota(lease_id)
            adaptive_engine.release_channel(ch["id"], model_id, status)
            return {"ok": False, "status": status, "err_body": err_body, "headers": hdrs, "ch": ch, "t0": t0}

        ait = resp.aiter_bytes()
        first_chunk = await asyncio.wait_for(_read_first_non_empty(ait), timeout=attempt_timeout)
        if not first_chunk:
            hdrs = dict(resp.headers)
            await resp.aclose()
            key_rotator.release_channel_quota(lease_id)
            adaptive_engine.release_channel(ch["id"], model_id, 502)
            return {"ok": False, "status": 502, "err_body": b"Empty stream", "headers": hdrs, "ch": ch, "t0": t0}

        inline_err = stream_normalizer.extract_inline_error(first_chunk)
        if inline_err is not None:
            in_code, in_body = inline_err
            hdrs = dict(resp.headers)
            await resp.aclose()
            key_rotator.release_channel_quota(lease_id)
            adaptive_engine.release_channel(ch["id"], model_id, in_code)
            return {"ok": False, "status": in_code, "err_body": in_body, "headers": hdrs, "ch": ch, "t0": t0}

        return {
            "ok": True,
            "resp": resp,
            "ait": ait,
            "first_chunk": first_chunk,
            "headers": dict(resp.headers),
            "ch": ch,
            "model_id": model_id,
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
        adaptive_engine.cancel_channel(ch["id"], model=model_id)
        raise
    except Exception as exc:
        if resp is not None:
            try:
                await resp.aclose()
            except Exception:
                pass
        err_code = upstream_client.exception_status_code(exc)
        err_msg = upstream_client.format_upstream_exception(exc)
        key_rotator.release_channel_quota(lease_id)
        adaptive_engine.release_channel(ch["id"], model_id, err_code)
        return {"ok": False, "status": err_code, "err_body": err_msg.encode("utf-8"), "headers": {}, "ch": ch, "t0": t0}


async def _close_winner(res: dict) -> None:
    if res.get("ok"):
        try:
            await res["resp"].aclose()
        except Exception:
            pass
        key_rotator.release_channel_quota(res["lease_id"])
        adaptive_engine.cancel_channel(res["ch"]["id"], model=res.get("model_id"))


async def race_first_chunk(
    client,
    primary_ch: dict,
    backup_ch: dict | None,
    payload: dict,
    est_tokens: int,
    attempt_timeout: float = 45.0,
) -> dict:
    """
    Executes primary_ch; if it stalls past adaptive TTFT deadline and backup_ch is available
    within the 10% hedge budget, launches backup_ch and returns the first healthy stream.
    """
    record_vip_request()
    model_id = payload.get("model", "")
    ewma_s = adaptive_engine.get_channel_ewma_ttft_sec(primary_ch["id"], model=model_id)
    deadline = max(_MIN_DEADLINE_SEC, min(_MAX_DEADLINE_SEC, ewma_s * 1.5))

    t_primary = asyncio.create_task(
        _open_and_read_first_chunk(client, primary_ch, payload, est_tokens, attempt_timeout=attempt_timeout)
    )

    if not backup_ch or not can_hedge():
        res = await t_primary
        res["failures"] = [] if res.get("ok") else [res]
        return res

    done, _ = await asyncio.wait({t_primary}, timeout=deadline)
    if t_primary in done:
        res = t_primary.result()
        res["failures"] = [] if res.get("ok") else [res]
        return res

    # Primary stalled past adaptive TTFT deadline -> launch staggered hedge!
    _hedged_ts.append(time.monotonic())
    log.info("[HedgedRacer] Primary #%d stalled > %.1fs; hedging with #%d", primary_ch["id"], deadline, backup_ch["id"])
    t_backup = asyncio.create_task(
        _open_and_read_first_chunk(client, backup_ch, payload, est_tokens, attempt_timeout=attempt_timeout)
    )

    tasks = {t_primary, t_backup}
    failures: list[dict] = []
    last_res: dict | None = None
    while tasks:
        finished, tasks = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        winner: dict | None = None
        for task in finished:
            res = task.result()
            last_res = res
            if res.get("ok"):
                if winner is None:
                    winner = res
                else:
                    await _close_winner(res)
            else:
                failures.append(res)
        if winner is not None:
            # Cancel remaining slower task
            for rem in tasks:
                rem.cancel()
                try:
                    rem_res = await rem
                    if isinstance(rem_res, dict) and rem_res.get("ok"):
                        await _close_winner(rem_res)
                except (asyncio.CancelledError, Exception):
                    pass
            winner["failures"] = failures
            return winner
        if not tasks:
            out = dict(
                last_res
                or {
                    "ok": False,
                    "status": 502,
                    "err_body": b"Hedged race failed",
                    "headers": {},
                    "ch": primary_ch,
                }
            )
            out["failures"] = failures
            return out

    res = await t_primary
    res["failures"] = [] if res.get("ok") else [res]
    return res
