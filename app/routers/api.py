"""
Dashboard API Router: Telemetry, Playground, Channels CRUD + Test,
API Tokens management, and Live Gateway Settings.
"""

import secrets
import time
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.core import (
    adaptive_engine,
    hedged_racer,
    key_rotator,
    metadata_loader,
    settings_store,
    smart_router,
    upstream_client,
)
from app.core.database import get_connection, init_db
from app.core.telemetry import (
    get_errors_paginated,
    get_live_metrics,
    get_live_monitor,
    get_logs_paginated,
    get_model_detail,
    get_provider_detail,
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
    models: str = ""
    priority: int = 10
    rpm_limit: int = 15
    rpd_limit: int = 1500


class ChannelUpdateRequest(BaseModel):
    name: str | None = None
    type: int | None = None
    key: str | None = None
    base_url: str | None = None
    models: str | None = None
    priority: int | None = None
    rpm_limit: int | None = None
    rpd_limit: int | None = None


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
):
    return JSONResponse(get_logs_paginated(page=page, limit=limit, provider=provider, mode=mode, date_str=date, q=q))


@router.get("/errors")
async def api_errors(
    page: int = 1,
    limit: int = 30,
    code: str = "all",
    date: str | None = None,
    q: str = "",
):
    return JSONResponse(get_errors_paginated(page=page, limit=limit, code=code, date_str=date, q=q))


@router.get("/routing-logs")
async def api_routing_logs(limit: int = 50, outcome: str = "all", q: str = ""):
    return JSONResponse(get_routing_logs(limit=limit, outcome=outcome, q=q))


@router.get("/monitor")
async def api_monitor():
    return JSONResponse(get_live_monitor())


@router.get("/model-raw/{model_id:path}")
async def api_model_raw(model_id: str):
    raw = metadata_loader.get_model_raw_json(model_id)
    if raw is None:
        return JSONResponse(status_code=404, content={"error": "Raw metadata not found"})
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
    init_db()
    conn = get_connection()
    cur = conn.execute(
        """INSERT INTO channels (name, type, key, base_url, models, status, priority, weight, rpm_limit, rpd_limit, created_at)
           VALUES (?, ?, ?, ?, ?, 1, ?, 1, ?, ?, ?)""",
        (
            payload.name.strip(),
            payload.type,
            payload.key.strip(),
            payload.base_url.strip(),
            payload.models.strip(),
            payload.priority,
            payload.rpm_limit,
            payload.rpd_limit,
            int(time.time()),
        ),
    )
    new_id = cur.lastrowid
    conn.commit()
    conn.close()
    key_rotator.invalidate_cache()
    return JSONResponse({"id": new_id, "status": "created"})


@router.put("/channels/{channel_id}")
async def api_update_channel(channel_id: int, payload: ChannelUpdateRequest):
    conn = get_connection()
    row = conn.execute("SELECT id FROM channels WHERE id = ?", (channel_id,)).fetchone()
    if not row:
        conn.close()
        return JSONResponse(status_code=404, content={"error": "Channel not found"})

    fields = []
    values = []
    for col in ("name", "type", "key", "base_url", "models", "priority", "rpm_limit", "rpd_limit"):
        val = getattr(payload, col)
        if val is not None:
            if col == "key" and not str(val).strip():
                continue  # keep existing key if left blank on edit
            fields.append(f"{col} = ?")
            values.append(val.strip() if isinstance(val, str) else val)

    if fields:
        values.append(channel_id)
        conn.execute(f"UPDATE channels SET {', '.join(fields)} WHERE id = ?", tuple(values))
        conn.commit()
    conn.close()
    key_rotator.invalidate_cache()
    return JSONResponse({"id": channel_id, "status": "updated"})


@router.post("/channels/{channel_id}/toggle")
async def api_toggle_channel(channel_id: int):
    conn = get_connection()
    row = conn.execute("SELECT status FROM channels WHERE id = ?", (channel_id,)).fetchone()
    if not row:
        conn.close()
        return JSONResponse(status_code=404, content={"error": "Channel not found"})
    new_status = 0 if row[0] == 1 else 1
    conn.execute("UPDATE channels SET status = ? WHERE id = ?", (new_status, channel_id))
    conn.commit()
    conn.close()
    key_rotator.invalidate_cache()
    return JSONResponse({"id": channel_id, "status": "Active" if new_status == 1 else "Disabled"})


@router.delete("/channels/{channel_id}")
async def api_delete_channel(channel_id: int):
    conn = get_connection()
    conn.execute("DELETE FROM channels WHERE id = ?", (channel_id,))
    conn.commit()
    conn.close()
    key_rotator.invalidate_cache()
    return JSONResponse({"id": channel_id, "status": "deleted"})


@router.post("/channels/{channel_id}/test")
async def api_test_channel(channel_id: int, request: Request):
    """Tests a specific channel key live against its upstream provider."""
    conn = get_connection()
    row = conn.execute(
        "SELECT id, name, type, key, base_url, models FROM channels WHERE id = ?",
        (channel_id,),
    ).fetchone()
    conn.close()
    if not row:
        return JSONResponse(status_code=404, content={"success": False, "error": "Channel not found"})

    cid, name, ctype, key, base_url, models_str = row
    models = [m.strip() for m in (models_str or "").split(",") if m.strip() and "whisper" not in m and "orpheus" not in m]
    test_model = models[0] if models else "gemini-3.5-flash-lite"
    ch = {"id": cid, "name": name, "type": ctype, "key": key, "base_url": base_url or ""}

    client = request.app.state.http_client
    t0 = time.monotonic()
    try:
        body, status = await upstream_client.send_non_stream_direct(
            client,
            ch,
            {"model": test_model, "messages": [{"role": "user", "content": "Reply OK"}], "max_tokens": 5},
            timeout=15.0,
        )
        ms = round((time.monotonic() - t0) * 1000, 1)
        return JSONResponse({
            "success": status == 200,
            "status_code": status,
            "latency_ms": ms,
            "model": test_model,
            "error": "" if status == 200 else body.decode("utf-8", errors="ignore")[:200],
        })
    except Exception as exc:
        return JSONResponse({
            "success": False,
            "status_code": 502,
            "latency_ms": round((time.monotonic() - t0) * 1000, 1),
            "model": test_model,
            "error": str(exc),
        })


# ─────────────────────── API Tokens (Virtual Keys) ───────────────────────────

@router.get("/tokens")
async def api_list_tokens():
    init_db()
    conn = get_connection()
    rows = conn.execute(
        """SELECT id, name, key, status, allowed_models, used_requests, used_tokens, created_at
           FROM api_tokens ORDER BY id DESC"""
    ).fetchall()
    conn.close()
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
    init_db()
    new_key = "sk-mdd-" + secrets.token_urlsafe(24)
    now = int(time.time())
    conn = get_connection()
    cur = conn.execute(
        """INSERT INTO api_tokens (name, key, status, allowed_models, used_requests, used_tokens, created_at)
           VALUES (?, ?, 1, ?, 0, 0, ?)""",
        (payload.name.strip(), new_key, payload.allowed_models.strip(), now),
    )
    new_id = cur.lastrowid
    conn.commit()
    conn.close()
    return JSONResponse({"id": new_id, "name": payload.name.strip(), "key": new_key})


@router.post("/tokens/{token_id}/toggle")
async def api_toggle_token(token_id: int):
    conn = get_connection()
    row = conn.execute("SELECT status FROM api_tokens WHERE id = ?", (token_id,)).fetchone()
    if not row:
        conn.close()
        return JSONResponse(status_code=404, content={"error": "Token not found"})
    new_status = 0 if row[0] == 1 else 1
    conn.execute("UPDATE api_tokens SET status = ? WHERE id = ?", (new_status, token_id))
    conn.commit()
    conn.close()
    return JSONResponse({"id": token_id, "status": "Active" if new_status == 1 else "Disabled"})


@router.delete("/tokens/{token_id}")
async def api_delete_token(token_id: int):
    conn = get_connection()
    conn.execute("DELETE FROM api_tokens WHERE id = ?", (token_id,))
    conn.commit()
    conn.close()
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
    """Resets all Smart Router Circuit Breakers and per-key cooldowns."""
    cb_cnt = len(smart_router._health_registry)
    smart_router._health_registry.clear()
    key_cnt = len(key_rotator._key_health)
    key_rotator._key_health.clear()
    return JSONResponse({"status": "reset", "models_cleared": cb_cnt, "keys_cleared": key_cnt})


@router.post("/system/clear-cache")
async def api_clear_cache():
    from app.routers import v1 as v1_router
    cleared = v1_router.clear_response_cache()
    return JSONResponse({"status": "cleared", "entries_removed": cleared})


@router.post("/system/rebuild-registry")
async def api_rebuild_registry():
    reg = metadata_loader.build_registry_file()
    metadata_loader.load_all_metadata(force_reload=True)
    return JSONResponse({"status": "rebuilt", "models_count": len(reg)})


@router.post("/system/prune-logs")
async def api_prune_logs(days: int = 30):
    cutoff = int(time.time()) - (max(1, days) * 86400)
    conn = get_connection()
    cur = conn.execute("DELETE FROM logs WHERE created_at < ?", (cutoff,))
    deleted = cur.rowcount
    conn.commit()
    conn.close()
    return JSONResponse({"status": "pruned", "deleted_rows": deleted})


@router.delete("/errors")
async def api_clear_errors():
    conn = get_connection()
    cur = conn.execute("DELETE FROM error_logs")
    deleted = cur.rowcount
    conn.commit()
    conn.close()
    return JSONResponse({"status": "cleared", "deleted_rows": deleted})
