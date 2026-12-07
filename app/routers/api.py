"""
Dashboard API Router: Telemetry, Playground, Channels CRUD + Test,
API Tokens management, and Live Gateway Settings.
"""

import asyncio
import hashlib
import json
import secrets
import time
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel

from app.core import (
    adaptive_engine,
    discovery,
    execution,
    hedged_racer,
    key_rotator,
    providers,
    quota_tracker,
    registry,
    settings_store,
    smart_router,
    telemetry_writer,
)
from app.core.database import _extract_owner_label, db_connection, init_db
from app.core.telemetry import (
    get_errors_paginated,
    get_live_metrics,
    get_live_monitor,
    get_logs_paginated,
    get_model_detail,
    get_provider_detail,
    get_request_trace,
    get_routing_logs,
    get_usage_analytics,
    test_model_chat,
)

router = APIRouter(prefix="/api", tags=["Dashboard API"])


@router.get("/adaptive")
async def api_adaptive_stats():
    """Returns AIMD concurrency limits, Thompson Sampling arms, and Hedged Racing budget stats."""
    return JSONResponse({
        "adaptive": adaptive_engine.get_adaptive_snapshot(),
        "hedging": hedged_racer.get_hedge_stats(),
        "key_health": key_rotator.get_key_health_snapshot(),
    })


class PlaygroundRequest(BaseModel):
    model: str = "mdd-auto"
    message: str = "Hello"


class ChannelCreateRequest(BaseModel):
    name: str
    type: int = 24
    key: str
    base_url: str = ""
    tier: str = "free"
    account_group: str = ""
    owner_label: str = ""
    models: str = ""
    priority: int = 10


class ChannelUpdateRequest(BaseModel):
    name: str | None = None
    type: int | None = None
    key: str | None = None
    base_url: str | None = None
    tier: str | None = None
    account_group: str | None = None
    owner_label: str | None = None
    models: str | None = None
    priority: int | None = None


class TokenCreateRequest(BaseModel):
    name: str
    allowed_models: str = ""


@router.get("/status")
async def api_status(request: Request):
    client = request.app.state.http_client
    return await get_live_metrics(client)


@router.post("/playground")
async def api_playground(payload: PlaygroundRequest, request: Request):
    client = request.app.state.http_client
    return await test_model_chat(client, payload.model, payload.message)


@router.get("/router-stats")
async def router_stats():
    return JSONResponse(smart_router.get_routing_stats())


@router.get("/usage")
async def api_usage(days: int = 7, date: str | None = None):
    return JSONResponse(get_usage_analytics(days=days, date_str=date))


@router.get("/logs")
async def api_logs(
    page: int = 1,
    limit: int = 30,
    provider: str = "all",
    mode: str = "all",
    date: str | None = None,
    q: str = "",
    sort: str = "id",
    dir: str = "desc",
):
    return JSONResponse(
        get_logs_paginated(
            page=page, limit=limit, provider=provider, mode=mode, date_str=date, q=q, sort_by=sort, sort_dir=dir
        )
    )


@router.get("/errors")
async def api_errors(
    page: int = 1,
    limit: int = 30,
    code: str = "all",
    provider: str = "all",
    date: str | None = None,
    q: str = "",
    severity: str = "all",
):
    return JSONResponse(
        get_errors_paginated(page=page, limit=limit, code=code, provider=provider, date_str=date, q=q, severity=severity)
    )


@router.get("/logs/stream")
async def api_logs_stream(request: Request):
    """Server-Sent Events delta notifier for real-time Activity Live Tail."""
    from app.core.logs_query import get_telemetry_stream_cursor

    async def _event_gen():
        last_l, last_e, last_r = await asyncio.to_thread(get_telemetry_stream_cursor)
        yield f"event: ready\ndata: {json.dumps({'logs_id': last_l, 'errors_id': last_e, 'routing_id': last_r})}\n\n"
        ticks = 0
        try:
            while ticks < 2400:
                if await request.is_disconnected():
                    break
                await asyncio.sleep(1.5)
                ticks += 1
                cur_l, cur_e, cur_r = await asyncio.to_thread(get_telemetry_stream_cursor)
                if cur_l != last_l or cur_e != last_e or cur_r != last_r:
                    last_l, last_e, last_r = cur_l, cur_e, cur_r
                    yield f"event: update\ndata: {json.dumps({'logs_id': cur_l, 'errors_id': cur_e, 'routing_id': cur_r})}\n\n"
                elif ticks % 10 == 0:
                    yield "event: ping\ndata: {}\n\n"
        except asyncio.CancelledError:
            pass

    return StreamingResponse(
        _event_gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"},
    )


@router.get("/routing-logs")
async def api_routing_logs(
    page: int = 1,
    limit: int = 30,
    outcome: str = "all",
    provider: str = "all",
    date: str | None = None,
    q: str = "",
):
    return JSONResponse(
        get_routing_logs(page=page, limit=limit, outcome=outcome, provider=provider, date_str=date, q=q)
    )


@router.get("/monitor")
async def api_monitor():
    return JSONResponse(get_live_monitor())


@router.get("/model-raw/{model_id:path}")
async def api_model_raw(model_id: str):
    raw = registry.get_model(model_id)
    if raw is None:
        return JSONResponse(status_code=404, content={"error": "Model metadata not found"})
    return JSONResponse({"id": model_id, "raw": raw})


@router.get("/model/{model_id:path}")
async def api_model_detail(model_id: str):
    return JSONResponse(get_model_detail(model_id))


@router.get("/provider/{provider_name}")
async def api_provider_detail(provider_name: str, request: Request):
    client = request.app.state.http_client
    return JSONResponse(await get_provider_detail(client, provider_name))


# ─────────────────────── Channels CRUD + Live Test ───────────────────────────

@router.post("/channels")
async def api_create_channel(payload: ChannelCreateRequest):
    clean_name = payload.name.strip()
    if not clean_name:
        return JSONResponse(status_code=400, content={"error": "Channel name must not be empty"})
    clean_key = payload.key.strip()
    if not clean_key and payload.type != 99:
        return JSONResponse(status_code=400, content={"error": "API key must not be empty"})
    init_db()
    fp = hashlib.sha256(clean_key.encode("utf-8")).hexdigest()[:8] if clean_key else ""
    prov = providers.get_provider(payload.type)
    q_scope = prov.quota_scope if prov else "per_model"
    r_tz = prov.reset_timezone if prov else "UTC"
    owner_label = (payload.owner_label or "").strip() or _extract_owner_label(clean_name)
    now = int(time.time())

    with db_connection() as conn:
        cur = conn.execute(
            """INSERT INTO channels (
                   name, type, key, key_fingerprint, base_url,
                   tier, account_group, owner_label, quota_scope, reset_timezone,
                   status, priority, created_at
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)""",
            (
                clean_name,
                payload.type,
                clean_key,
                fp,
                payload.base_url.strip(),
                (payload.tier or "free").strip(),
                (payload.account_group or f"{prov.slug if prov else 'prov'}_{fp}").strip(),
                owner_label,
                q_scope,
                r_tz,
                payload.priority,
                now,
            ),
        )
        new_id = cur.lastrowid
        conn.commit()
    discovery.seed_foundation_from_ssot()
    if payload.models and payload.models.strip():
        discovery.sync_channel_models_override(new_id, payload.type, payload.models)
    key_rotator.invalidate_cache()
    return JSONResponse({"id": new_id, "status": "created"})


@router.put("/channels/{channel_id}")
async def api_update_channel(channel_id: int, payload: ChannelUpdateRequest):
    with db_connection() as conn:
        row = conn.execute("SELECT id, type FROM channels WHERE id = ?", (channel_id,)).fetchone()
        if not row:
            return JSONResponse(status_code=404, content={"error": "Channel not found"})

        fields = []
        values = []
        for col in ("name", "type", "key", "base_url", "tier", "account_group", "owner_label", "priority"):
            val = getattr(payload, col)
            if val is not None:
                if col == "key":
                    clean_k = str(val).strip()
                    if not clean_k:
                        continue
                    fields.append("key = ?")
                    values.append(clean_k)
                    fields.append("key_fingerprint = ?")
                    values.append(hashlib.sha256(clean_k.encode("utf-8")).hexdigest()[:8])
                    continue
                fields.append(f"{col} = ?")
                values.append(val.strip() if isinstance(val, str) else val)

        if fields:
            values.append(channel_id)
            conn.execute(f"UPDATE channels SET {', '.join(fields)} WHERE id = ?", tuple(values))
            conn.commit()
    if payload.models is not None and payload.models.strip():
        target_type = payload.type if payload.type is not None else row[1]
        discovery.sync_channel_models_override(channel_id, target_type, payload.models)
    key_rotator.invalidate_cache()
    return JSONResponse({"id": channel_id, "status": "updated"})


@router.post("/channels/{channel_id}/toggle")
async def api_toggle_channel(channel_id: int):
    with db_connection() as conn:
        row = conn.execute("SELECT status FROM channels WHERE id = ?", (channel_id,)).fetchone()
        if not row:
            return JSONResponse(status_code=404, content={"error": "Channel not found"})
        new_status = 0 if row[0] == 1 else 1
        conn.execute("UPDATE channels SET status = ? WHERE id = ?", (new_status, channel_id))
        conn.commit()
    key_rotator.invalidate_cache()
    return JSONResponse({"id": channel_id, "status": "Active" if new_status == 1 else "Disabled"})


@router.delete("/channels/{channel_id}")
async def api_delete_channel(channel_id: int):
    with db_connection() as conn:
        conn.execute("DELETE FROM channels WHERE id = ?", (channel_id,))
        conn.commit()
    key_rotator.invalidate_cache()
    return JSONResponse({"id": channel_id, "status": "deleted"})


@router.post("/channels/{channel_id}/test")
async def api_test_channel(channel_id: int, request: Request):
    """Tests a specific channel key live against its upstream provider via unified execution."""
    with db_connection() as conn:
        row = conn.execute(
            "SELECT id, name, type, key, base_url, priority, quota_scope, reset_timezone FROM channels WHERE id = ?",
            (channel_id,),
        ).fetchone()
        if not row:
            return JSONResponse(status_code=404, content={"success": False, "error": "Channel not found"})

        cid, name, ctype, key, base_url, priority, q_scope, r_tz = row
        m_row = conn.execute(
            """SELECT cml.model_id FROM channel_model_limits cml
               LEFT JOIN models_catalog mc ON mc.model_id = cml.model_id
               WHERE cml.channel_id = ? AND cml.model_id != '*' AND cml.entitlement = 'verified'
                     AND COALESCE(mc.endpoint_kind, 'chat') = 'chat'
                     AND COALESCE(mc.is_alias, 0) = 0
               ORDER BY cml.model_id ASC LIMIT 1""",
            (cid,),
        ).fetchone()
        if not m_row:
            m_row = conn.execute(
                """SELECT model_id FROM models_catalog
                   WHERE provider_type = ? AND COALESCE(endpoint_kind, 'chat') = 'chat'
                         AND status = 'active' AND COALESCE(is_alias, 0) = 0
                   ORDER BY model_id ASC LIMIT 1""",
                (ctype,),
            ).fetchone()
    if m_row:
        test_model = m_row[0]
    else:
        cat_models = [
            m["model_id"]
            for m in registry.list_models(endpoint_kind="chat", status="active")
            if m.get("provider_type") == ctype and not m.get("is_alias")
        ]
        test_model = cat_models[0] if cat_models else "gemini-3.5-flash-lite"

    ch = {
        "id": cid,
        "name": name,
        "type": ctype,
        "key": (key or "").strip(),
        "base_url": base_url or "",
        "priority": priority or 10,
        "quota_scope": q_scope,
        "reset_timezone": r_tz,
    }
    client = request.app.state.http_client
    res = await execution.execute_non_stream_attempt(
        client,
        ch,
        test_model,
        {"model": test_model, "messages": [{"role": "user", "content": "Reply OK"}], "max_tokens": 5},
        est_tokens=32,
        timeout=15.0,
        token_name="channel-test",
        log_request=True,
        log_error=True,
        update_router_stats=False,
    )
    return JSONResponse({
        "success": res.ok,
        "status_code": res.status_code,
        "latency_ms": round(res.elapsed_sec * 1000, 1),
        "model": test_model,
        "error": "" if res.ok else res.body.decode("utf-8", errors="ignore")[:200],
    })


# ─────────────────────── API Tokens (Virtual Keys) ───────────────────────────

@router.get("/tokens")
async def api_list_tokens():
    init_db()
    with db_connection() as conn:
        rows = conn.execute(
            """SELECT id, name, key, status, allowed_models, used_requests, used_tokens, created_at
               FROM api_tokens ORDER BY id DESC"""
        ).fetchall()
    return JSONResponse({
        "tokens": [
            {
                "id": r[0],
                "name": r[1],
                "key_preview": f"{r[2][:10]}...{r[2][-4:]}" if len(r[2]) > 14 else r[2],
                "key": r[2],
                "status": "Active" if r[3] == 1 else "Disabled",
                "allowed_models": r[4],
                "used_requests": r[5],
                "used_tokens": r[6],
                "created_at": r[7],
            }
            for r in rows
        ]
    })


@router.post("/tokens")
async def api_create_token(payload: TokenCreateRequest):
    clean_name = payload.name.strip()
    if not clean_name:
        return JSONResponse(status_code=400, content={"error": "Token name must not be empty"})
    init_db()
    new_key = "sk-mdd-" + secrets.token_urlsafe(24)
    now = int(time.time())
    with db_connection() as conn:
        cur = conn.execute(
            """INSERT INTO api_tokens (name, key, status, allowed_models, used_requests, used_tokens, created_at)
               VALUES (?, ?, 1, ?, 0, 0, ?)""",
            (clean_name, new_key, payload.allowed_models.strip(), now),
        )
        new_id = cur.lastrowid
        conn.commit()
    return JSONResponse({"id": new_id, "name": clean_name, "key": new_key})


@router.post("/tokens/{token_id}/toggle")
async def api_toggle_token(token_id: int):
    with db_connection() as conn:
        row = conn.execute("SELECT status FROM api_tokens WHERE id = ?", (token_id,)).fetchone()
        if not row:
            return JSONResponse(status_code=404, content={"error": "Token not found"})
        new_status = 0 if row[0] == 1 else 1
        conn.execute("UPDATE api_tokens SET status = ? WHERE id = ?", (new_status, token_id))
        conn.commit()
    return JSONResponse({"id": token_id, "status": "Active" if new_status == 1 else "Disabled"})


@router.delete("/tokens/{token_id}")
async def api_delete_token(token_id: int):
    with db_connection() as conn:
        conn.execute("DELETE FROM api_tokens WHERE id = ?", (token_id,))
        conn.commit()
    return JSONResponse({"id": token_id, "status": "deleted"})


# ─────────────────────── Gateway Settings ────────────────────────────────────

@router.get("/settings")
async def api_get_settings():
    return JSONResponse(settings_store.get_all_settings())


@router.put("/settings")
async def api_update_settings(request: Request):
    try:
        payload = await request.json()
    except Exception:
        return JSONResponse(status_code=400, content={"error": "Invalid JSON"})
    updated = settings_store.update_settings(payload)
    return JSONResponse({"status": "saved", "settings": updated})


# ─────────────────────── System & Maintenance Actions ────────────────────────

@router.post("/system/reset-circuits")
async def api_reset_circuits():
    """Resets all Smart Router Circuit Breakers and non-daily runtime cooldowns."""
    cb_cnt = len(smart_router._health_registry)
    smart_router._health_registry.clear()
    rt_cnt = key_rotator.reset_health(include_daily=False)
    return JSONResponse({"status": "reset", "models_cleared": cb_cnt, "keys_cleared": rt_cnt})


@router.post("/system/clear-cache")
async def api_clear_cache():
    from app.routers import v1 as v1_router
    cleared = v1_router.clear_response_cache()
    return JSONResponse({"status": "cleared", "entries_removed": cleared})


@router.post("/system/rebuild-registry")
async def api_rebuild_registry():
    cat = registry.reload_catalog()
    seeded = discovery.seed_foundation_from_ssot()
    return JSONResponse({"status": "rebuilt", "models_count": len(cat.get("models", {})), **seeded})


# ─────────────────────── Foundation Inventory & Discovery ────────────────────

@router.get("/foundation/inventory")
async def api_foundation_inventory():
    """Returns full SSOT inventory: providers, channels, models_catalog, channel_model_limits, and snapshots."""
    return JSONResponse(discovery.get_foundation_inventory())


@router.post("/foundation/discover")
async def api_foundation_discover(request: Request):
    """Triggers zero-cost live metadata & auth discovery across all active channels."""
    client = request.app.state.http_client
    result = await discovery.sync_all_channels(client)
    quota_tracker.sync_runtime_states_from_db()
    return JSONResponse({"status": "synced", **result})


# ─────────────────────── Quota Matrix & Runtime Control ──────────────────────

@router.get("/quotas/matrix")
async def api_quotas_matrix():
    """Returns full live (channel x model) quota matrix with limits, usage, remaining, and state."""
    return JSONResponse(quota_tracker.get_quota_matrix())


@router.post("/quotas/sync")
async def api_quotas_sync(request: Request):
    """Rolls over expired cooldowns/daily blocks and refreshes OpenRouter /auth/key balances."""
    rolled = quota_tracker.rollover_expired_states()
    client = getattr(request.app.state, "http_client", None)
    or_res = await discovery.sync_openrouter_auth_keys(client) if client else []
    quota_tracker.sync_runtime_states_from_db()
    return JSONResponse({
        "status": "synced",
        "rolled_over": rolled,
        "openrouter_channels": len(or_res),
        "matrix": quota_tracker.get_quota_matrix(),
    })


@router.post("/quotas/reset-state")
async def api_quotas_reset_state(request: Request):
    """Manually clears runtime isolation states (optionally for a single channel/model or daily)."""
    body = {}
    try:
        body = await request.json()
    except Exception:
        body = {}
    channel_id = body.get("channel_id")
    model_id = body.get("model_id")
    include_daily = bool(body.get("include_daily", False))
    cleared = key_rotator.reset_health(
        channel_id=int(channel_id) if channel_id is not None else None,
        model_id=str(model_id) if model_id else None,
        include_daily=include_daily,
    )
    return JSONResponse({"status": "reset", "cleared": cleared})


@router.get("/trace/{request_id}")
async def api_request_trace(request_id: str):
    """Returns correlated routing decision, upstream errors, and final request log for a request_id."""
    return JSONResponse(get_request_trace(request_id))


@router.post("/system/prune-logs")
async def api_prune_logs(days: int = 30):
    err_days = min(max(1, days), int(settings_store.get_setting("error_retention_days") or 14))
    stats = telemetry_writer.prune_old_records(log_days=days, error_days=err_days)
    return JSONResponse({"status": "pruned", **stats})


@router.delete("/errors")
async def api_clear_errors():
    with db_connection() as conn:
        cur = conn.execute("DELETE FROM error_logs")
        deleted = cur.rowcount
        conn.commit()
    return JSONResponse({"status": "cleared", "deleted_rows": deleted})


@router.delete("/logs")
async def api_clear_all_logs():
    stats = telemetry_writer.clear_all_logs()
    return JSONResponse({"status": "cleared", **stats})
