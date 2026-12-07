"""
Near-Expiry Canary Prober & Periodic Zero-Cost OpenRouter Balance Sync.
- Runs every 45s to roll over expired `blocked_until` states and micro-probe ONLY
  non-low-RPD models in `COOLDOWN_MINUTE` (never burns RPD on EXHAUSTED_DAILY /
  QUOTA_ZERO or low-RPD <= 50 models).
- Every 5 minutes refreshes OpenRouter `/api/v1/auth/key` balances at zero token cost.
"""

import asyncio
import logging
import time

from app.core import discovery, key_rotator, quota_tracker, settings_store, telemetry_writer, upstream_client

log = logging.getLogger("canary_prober")

_PROBE_INTERVAL_SEC = 45.0
_NEAR_EXPIRY_SEC = 20
_MAX_PROBES_PER_CYCLE = 2
_OPENROUTER_SYNC_INTERVAL_SEC = 300.0
_PRUNE_INTERVAL_SEC = 21600.0
_last_openrouter_sync_mono = 0.0
_last_prune_mono = 0.0


async def probe_once(http_client, force_or_sync: bool = False) -> int:
    global _last_openrouter_sync_mono, _last_prune_mono
    quota_tracker.rollover_expired_states()

    now_mono = time.monotonic()
    if _last_prune_mono == 0.0:
        _last_prune_mono = now_mono
    elif (now_mono - _last_prune_mono) >= _PRUNE_INTERVAL_SEC:
        _last_prune_mono = now_mono
        try:
            log_days = int(settings_store.get_setting("log_retention_days") or 30)
            err_days = int(settings_store.get_setting("error_retention_days") or 14)
            stats = await asyncio.to_thread(
                telemetry_writer.prune_old_records,
                log_days=log_days,
                error_days=err_days,
            )
            if stats.get("deleted_rows"):
                log.info("[Retention] Pruned old records: %s", stats)
        except Exception as exc:
            log.debug("[Retention] auto-prune failed: %s", exc)
    if http_client is not None and (
        force_or_sync or (now_mono - _last_openrouter_sync_mono) >= _OPENROUTER_SYNC_INTERVAL_SEC
    ):
        _last_openrouter_sync_mono = now_mono
        try:
            await discovery.sync_openrouter_auth_keys(http_client)
            quota_tracker.sync_runtime_states_from_db()
        except Exception as exc:
            log.debug("[Canary] OpenRouter auth/key refresh failed: %s", exc)

    near_blocks = quota_tracker.list_near_expiry_blocks(within_sec=_NEAR_EXPIRY_SEC)[:_MAX_PROBES_PER_CYCLE]
    if not near_blocks:
        return 0

    all_channels = {c["id"]: c for c in key_rotator._load_active_channels()}
    restored = 0
    for blk in near_blocks:
        cid = blk["channel_id"]
        sk = blk["scope_key"]
        ch = all_channels.get(cid)
        if not ch or not ch.get("models_set"):
            continue
        if sk == "*":
            # Channel-wide COOLDOWN_MINUTE (never EXHAUSTED_DAILY, filtered above)
            test_model = "gemini-3.5-flash-lite" if "gemini-3.5-flash-lite" in ch["models_set"] else next(iter(ch["models_set"]))
        else:
            test_model = sk
        # Never waste a daily request probing low-RPD models; let blocked_until expire cleanly
        rpd_lim = (ch.get("model_limits", {}).get(test_model) or {}).get("rpd_limit") or ch.get("rpd_limit")
        if rpd_lim is not None and int(rpd_lim) <= 50:
            continue

        payload = {
            "model": test_model,
            "messages": [{"role": "user", "content": "ok"}],
            "max_tokens": 1,
            "stream": False,
        }
        try:
            _, status, hdrs = await upstream_client.send_non_stream_with_headers(
                http_client, ch, payload, timeout=15.0
            )
            quota_tracker.record_response_headers(
                cid, ch["type"], test_model, hdrs, quota_scope=ch.get("quota_scope")
            )
            if status == 200:
                key_rotator.mark_key_success(
                    cid, model_id=None if sk == "*" else test_model, quota_scope=ch.get("quota_scope"), provider_type=ch["type"]
                )
                restored += 1
                log.info("[Canary] Restored (%d, %s) via micro-probe", cid, test_model)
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
