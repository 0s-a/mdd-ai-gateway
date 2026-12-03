"""
Near-Expiry Canary Prober:
Wakes every 45s and probes at most 2 isolated channels whose cooldown
is within <= 20s of expiring, restoring them immediately upon recovery.
"""

import asyncio
import logging

from app.core import key_rotator, upstream_client

log = logging.getLogger("canary_prober")

_PROBE_INTERVAL_SEC = 45.0
_NEAR_EXPIRY_SEC = 20
_MAX_PROBES_PER_CYCLE = 2


async def probe_once(http_client) -> int:
    snap = key_rotator.get_key_health_snapshot()
    candidates = [
        cid for cid, info in snap.items()
        if not info.get("healthy", True) and info.get("cooldown_rem_sec", 999) <= _NEAR_EXPIRY_SEC
    ][:_MAX_PROBES_PER_CYCLE]

    if not candidates:
        return 0

    all_channels = {c["id"]: c for c in key_rotator._load_active_channels()}
    restored = 0
    for cid in candidates:
        ch = all_channels.get(cid)
        if not ch or not ch.get("models_set"):
            continue
        test_model = "gemini-3.5-flash-lite" if "gemini-3.5-flash-lite" in ch["models_set"] else next(iter(ch["models_set"]))
        payload = {
            "model": test_model,
            "messages": [{"role": "user", "content": "ok"}],
            "max_tokens": 1,
            "stream": False,
        }
        try:
            _, status = await upstream_client.send_non_stream_direct(http_client, ch, payload, timeout=15.0)
            if status == 200:
                key_rotator.mark_key_success(cid)
                restored += 1
                log.info("[Canary] Restored Channel #%d (%s) via micro-probe", cid, ch["name"])
        except Exception:
            pass
    return restored


async def canary_loop(app) -> None:
    while True:
        await asyncio.sleep(_PROBE_INTERVAL_SEC)
        try:
            client = getattr(app.state, "http_client", None)
            if client is not None:
                await probe_once(client)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.debug("[Canary] cycle error: %s", exc)
