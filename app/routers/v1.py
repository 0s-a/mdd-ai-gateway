"""
Standalone OpenAI-Compatible API (/v1/models, /v1/chat/completions, /v1/health)
Dispatches directly to Google Gemini, Groq Cloud, and OpenRouter using
KeyRotator (per-key Round-Robin + isolation), SmartRouter (mdd-auto),
Short-TTL Response Cache, and native SQLite telemetry logging.
"""

import hashlib
import json
import logging
import time

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse

from app.core import (
    adaptive_engine,
    context_optimizer,
    council,
    hedged_racer,
    key_rotator,
    session_engine,
    settings_store,
    smart_router,
    stream_normalizer,
    telemetry_writer,
    upstream_client,
)
from app.core.database import get_connection
from app.core.sanitizer import sanitize_chat_payload

log = logging.getLogger("v1_router")

router = APIRouter(prefix="/v1", tags=["OpenAI Compatible API"])

_LAST_RESORT = "gemini-3.5-flash-lite"
MAX_FAILOVER_RETRIES = smart_router.MAX_FAILOVER_RETRIES

_MDD_AUTO_ENTRY = {
    "id": "mdd-auto",
    "object": "model",
    "created": 1700000000,
    "owned_by": "mdd-ai-gateway",
    "description": (
        "Smart router: automatically selects the best model based on "
        "context size, language, capabilities, and live quota."
    ),
}

# Short-TTL in-memory cache for deterministic non-stream requests (temp <= 0.2)
_CACHE_TTL_SEC = 300.0
_CACHE_MAX_ITEMS = 128
_response_cache: dict[str, tuple[float, bytes, str]] = {}


def _cache_key(payload: dict) -> str | None:
    if payload.get("stream") or payload.get("tools"):
        return None
    temp = payload.get("temperature")
    if temp is not None and float(temp) > 0.2:
        return None
    raw = json.dumps(
        {"model": payload.get("model"), "messages": payload.get("messages"), "response_format": payload.get("response_format")},
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _cache_get(key: str) -> tuple[bytes, str] | None:
    entry = _response_cache.get(key)
    if not entry:
        return None
    exp, body, model = entry
    if time.monotonic() > exp:
        _response_cache.pop(key, None)
        return None
    return body, model


def _cache_set(key: str, body: bytes, model: str) -> None:
    if len(_response_cache) >= _CACHE_MAX_ITEMS:
        oldest = min(_response_cache, key=lambda k: _response_cache[k][0])
        _response_cache.pop(oldest, None)
    ttl = float(settings_store.get_setting("cache_ttl_sec") or _CACHE_TTL_SEC)
    _response_cache[key] = (time.monotonic() + ttl, body, model)


def clear_response_cache() -> int:
    cnt = len(_response_cache)
    _response_cache.clear()
    return cnt


def _authenticate_client_token(request: Request, requested_model: str) -> tuple[bool, str, str]:
    """
    Validates client Bearer token against `api_tokens`.
    Returns (allowed, token_name, error_message).
    """
    auth = request.headers.get("authorization", "")
    raw_key = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
    require_strict = bool(settings_store.get_setting("require_valid_token"))

    if not raw_key:
        if require_strict:
            return False, "", "Missing API key"
        return True, "", ""

    conn = get_connection()
    row = conn.execute(
        "SELECT name, status, allowed_models FROM api_tokens WHERE key = ?",
        (raw_key,),
    ).fetchone()
    conn.close()

    if not row:
        if require_strict:
            return False, "", "Invalid API key"
        return True, "", ""

    t_name, t_status, t_allowed = row
    if t_status != 1:
        return False, t_name, "API key is disabled"

    if t_allowed:
        allowed_set = {m.strip() for m in t_allowed.split(",") if m.strip()}
        if allowed_set and requested_model not in allowed_set:
            return False, t_name, f"Model '{requested_model}' not allowed for this API key"

    return True, t_name, ""


@router.get("/health")
async def health():
    """Standalone gateway health check."""
    t0 = time.monotonic()
    active_channels = 0
    db_ok = False
    try:
        conn = get_connection()
        active_channels = conn.execute(
            "SELECT COUNT(*) FROM channels WHERE status = 1"
        ).fetchone()[0]
        conn.close()
        db_ok = True
    except Exception:
        db_ok = False

    return JSONResponse({
        "status": "ok" if db_ok else "degraded",
        "version": "3.0.0-dev",
        "mode": "direct",
        "upstream": "direct-providers" if active_channels > 0 else "no-channels",
        "active_channels": active_channels,
        "db_latency_ms": round((time.monotonic() - t0) * 1000, 2),
        "smart_router": "active",
    })


@router.get("/models")
async def list_models():
    """Returns OpenAI-formatted model list from active channels + virtual profiles."""
    model_ids = key_rotator.list_active_model_ids()
    virtual_ids = set(smart_router.VIRTUAL_PROFILES)
    virtual_entries = [_MDD_AUTO_ENTRY] + [
        {
            "id": pid,
            "object": "model",
            "created": 1700000000,
            "owned_by": "mdd-ai-gateway",
            "description": f"MDD Role Profile ({pid})",
        }
        for pid in smart_router.VIRTUAL_PROFILES
        if pid != "mdd-auto"
    ]
    data = virtual_entries + [
        {
            "id": mid,
            "object": "model",
            "created": 1700000000,
            "owned_by": "mdd-ai-gateway",
        }
        for mid in model_ids
        if mid not in virtual_ids
    ]
    return JSONResponse(
        content={"object": "list", "data": data},
        headers={"X-MDD-Gateway": "v3.0-direct"},
    )


async def _resolve_model(
    payload: dict,
    client,
    sticky_model: str | None = None,
) -> tuple[dict, int]:
    req_model = payload.get("model", "mdd-auto")
    if req_model not in smart_router.VIRTUAL_PROFILES:
        return payload, 0

    messages = payload.get("messages", [])
    has_tools = bool(payload.get("tools"))
    wants_json = bool(
        isinstance(payload.get("response_format"), dict)
        and payload["response_format"].get("type") in ("json_object", "json_schema")
    )

    model, reason, row_id = await smart_router.pick_model(
        messages=messages,
        has_tools=has_tools,
        wants_json=wants_json,
        http_client=client,
        requested_profile=req_model,
        sticky_model=sticky_model,
    )
    return {**payload, "model": model}, row_id


def _should_retry(status_code: int) -> bool:
    return status_code in (401, 403, 413, 429, 500, 502, 503, 504)


def _parse_retry_after(headers) -> float | None:
    raw = headers.get("retry-after") if headers else None
    if not raw:
        return None
    try:
        return float(raw.strip())
    except Exception:
        return None


def _detect_pool_mode(request: Request, token_name: str) -> str:
    explicit = (request.headers.get("x-mdd-pool") or "").strip().lower()
    if explicit in ("vip", "background"):
        return explicit
    agent = (request.headers.get("x-mdd-agent") or "").strip().lower()
    if agent in ("compact", "summarizer", "batch") or token_name in ("MDD-MCP", "Fleet-Extraction-Key"):
        return "background"
    return "vip"


@router.post("/chat/completions")
async def chat_completions(request: Request):
    """Direct multi-provider chat completions with key rotation and failover."""
    try:
        raw_payload = await request.json()
    except Exception:
        return JSONResponse(
            status_code=400,
            content={"error": {"message": "Invalid JSON body", "type": "invalid_request_error"}},
        )

    clean_payload = sanitize_chat_payload(raw_payload)
    allowed, token_name, auth_err = _authenticate_client_token(
        request, clean_payload.get("model", "mdd-auto")
    )
    if not allowed:
        return JSONResponse(
            status_code=401,
            content={"error": {"message": auth_err, "type": "authentication_error"}},
        )

    cache_enabled = bool(settings_store.get_setting("cache_enabled"))
    ckey = _cache_key(clean_payload) if cache_enabled else None
    if ckey:
        cached = _cache_get(ckey)
        if cached:
            c_body, c_model = cached
            return Response(
                content=c_body,
                status_code=200,
                media_type="application/json",
                headers={
                    "X-MDD-Gateway": "v3.0-direct",
                    "X-MDD-Cache": "HIT",
                    "X-MDD-Model": c_model,
                },
            )

    client = request.app.state.http_client
    is_stream = bool(clean_payload.get("stream"))
    original_model = clean_payload.get("model", "mdd-auto")
    has_tools = bool(clean_payload.get("tools"))
    pool_mode = _detect_pool_mode(request, token_name)

    session_id = session_engine.derive_session_id(
        request.headers, clean_payload.get("messages", []), token_name=token_name
    )
    turn_count = session_engine.get_session_turn_count(session_id)
    est_tokens = max(512, len(json.dumps(clean_payload.get("messages", []), ensure_ascii=False)) // 4)

    opt_msgs, opt_stats = context_optimizer.optimize_context(
        clean_payload.get("messages", []),
        est_tokens=est_tokens,
        turn_count=turn_count,
    )
    if opt_stats["pruned_count"] > 0:
        clean_payload = {**clean_payload, "messages": opt_msgs}
        est_tokens = max(512, len(json.dumps(opt_msgs, ensure_ascii=False)) // 4)

    # Hybrid mdd-council for non-tool analytical requests
    if original_model == "mdd-council" and not has_tools and not is_stream:
        c_body, c_model = await council.run_hybrid_council(client, clean_payload, est_tokens)
        if c_body is not None:
            return Response(
                content=c_body,
                status_code=200,
                media_type="application/json",
                headers={
                    "X-MDD-Gateway": "v3.0-direct",
                    "X-MDD-Model": c_model,
                    "X-MDD-Original-Model": "mdd-council",
                    "X-MDD-Session": session_id,
                },
            )

    sticky_model, sticky_channel_id = session_engine.get_sticky_affinity(session_id)
    is_loop, escalated_model = session_engine.check_loop_escalation(
        session_id, clean_payload.get("messages", []), has_tools=has_tools
    )
    if is_loop and escalated_model and original_model in smart_router.VIRTUAL_PROFILES:
        clean_payload = {**clean_payload, "model": escalated_model}
        row_id = 0
        sticky_channel_id = None
    else:
        clean_payload, row_id = await _resolve_model(clean_payload, client, sticky_model=sticky_model)

    current_model = clean_payload["model"]
    tried_models: set[str] = set()
    last_err_body = b""
    last_status = 503

    for attempt in range(MAX_FAILOVER_RETRIES + 1):
        if attempt > 0:
            fallback = (
                smart_router.get_failover(
                    current_model, exclude=tried_models, has_tools=has_tools, est_tokens=est_tokens
                )
                or smart_router.pick_healthy_fallback(exclude=tried_models)
            )
            log.warning("[Failover] model %s -> %s", current_model, fallback)
            if row_id:
                smart_router.update_routing_outcome(row_id, "failover")
            current_model = fallback
            clean_payload = {**clean_payload, "model": current_model}
            sticky_channel_id = None

        tried_models.add(current_model)
        channels = key_rotator.get_healthy_channels_for_model(
            current_model, limit=9, pool_mode=pool_mode, preferred_channel_id=sticky_channel_id
        )
        if not channels:
            log.warning("No active channels for model %s", current_model)
            continue

        # Try Staggered First-Chunk Hedged Racing for VIP streaming when >= 2 channels exist
        if is_stream and pool_mode == "vip" and len(channels) >= 2:
            race_res = await hedged_racer.race_first_chunk(
                client, channels[0], channels[1], clean_payload, est_tokens
            )
            if race_res.get("ok"):
                win_ch = race_res["ch"]
                win_resp = race_res["resp"]
                win_ait = race_res["ait"]
                first_chunk = race_res["first_chunk"]
                win_lid = race_res["lease_id"]
                t0_win = race_res["t0"]
                ttft_ms = (time.monotonic() - t0_win) * 1000.0
                key_rotator.mark_key_success(win_ch["id"])
                session_engine.record_session_success(session_id, current_model, win_ch["id"])
                smart_router.record_success(current_model, ttft_ms)
                if row_id:
                    smart_router.update_routing_outcome(row_id, "success")

                async def raced_stream(
                    resp=win_resp, ait=win_ait, fc=first_chunk, channel=win_ch,
                    model_name=current_model, t0=t0_win, lid=win_lid, first_ttft=ttft_ms,
                ):
                    p_toks = 0
                    c_toks = 0
                    sse_buf = b""
                    is_gemini = channel.get("type") == 24
                    try:
                        for idx_c, chunk in enumerate([fc]):
                            usage = telemetry_writer.extract_usage_from_sse_chunk(chunk)
                            if usage:
                                p_toks, c_toks = usage
                            if is_gemini and b"thought_signature" in chunk:
                                sse_buf += chunk
                                while b"\n" in sse_buf:
                                    line, sse_buf = sse_buf.split(b"\n", 1)
                                    ls = line.strip()
                                    if ls.startswith(b"data: ") and ls != b"data: [DONE]":
                                        try:
                                            upstream_client.extract_thought_signatures_from_obj(json.loads(ls[6:]))
                                        except Exception:
                                            pass
                            yield stream_normalizer.normalize_sse_chunk(chunk)
                        async for chunk in ait:
                            usage = telemetry_writer.extract_usage_from_sse_chunk(chunk)
                            if usage:
                                p_toks, c_toks = usage
                            if is_gemini and b"thought_signature" in (sse_buf + chunk):
                                sse_buf += chunk
                                while b"\n" in sse_buf:
                                    line, sse_buf = sse_buf.split(b"\n", 1)
                                    ls = line.strip()
                                    if ls.startswith(b"data: ") and ls != b"data: [DONE]":
                                        try:
                                            upstream_client.extract_thought_signatures_from_obj(json.loads(ls[6:]))
                                        except Exception:
                                            pass
                            elif is_gemini:
                                sse_buf = chunk.rsplit(b"\n", 1)[-1] if b"\n" in chunk else (sse_buf + chunk)[-4096:]
                            yield stream_normalizer.normalize_sse_chunk(chunk)
                    finally:
                        elapsed = time.monotonic() - t0
                        key_rotator.commit_channel_quota(lid, p_toks + c_toks)
                        adaptive_engine.release_channel(channel["id"], model_name, 200, first_ttft)
                        telemetry_writer.record_request_log(model_name, channel, p_toks, c_toks, elapsed, True, token_name=token_name)
                        await resp.aclose()

                return StreamingResponse(
                    raced_stream(),
                    media_type="text/event-stream",
                    headers={
                        "Cache-Control": "no-cache",
                        "Connection": "keep-alive",
                        "X-Accel-Buffering": "no",
                        "X-MDD-Gateway": "v3.0-direct",
                        "X-MDD-Model": current_model,
                        "X-MDD-Original-Model": original_model,
                        "X-MDD-Channel": win_ch["name"],
                        "X-MDD-Session": session_id,
                        "X-MDD-Context-Saved": str(opt_stats["chars_saved"]),
                    },
                )
            else:
                st_code = race_res.get("status", 502)
                last_status = st_code
                last_err_body = race_res.get("err_body", b"")
                fail_ch = race_res.get("ch", channels[0])
                retry_after = _parse_retry_after(race_res.get("headers"))
                if st_code != 413:
                    key_rotator.mark_key_failure(fail_ch["id"], st_code, retry_after_sec=retry_after)
                channels = [c for c in channels if c["id"] != fail_ch["id"]]

        # Try remaining healthy rotated keys before model-level failover
        for ch in channels:
            t_req = time.monotonic()
            lease_id = key_rotator.reserve_channel_quota(ch["id"], est_tokens=est_tokens)

            if is_stream:
                try:
                    upstream_resp = await upstream_client.send_stream_direct(client, ch, clean_payload)
                except Exception as exc:
                    key_rotator.release_channel_quota(lease_id)
                    key_rotator.mark_key_failure(ch["id"], 502)
                    telemetry_writer.record_error_log(ch, current_model, 502, str(exc))
                    last_status = 502
                    continue

                if _should_retry(upstream_resp.status_code):
                    retry_after = _parse_retry_after(upstream_resp.headers)
                    err_body = await upstream_resp.aread()
                    await upstream_resp.aclose()
                    key_rotator.release_channel_quota(lease_id)
                    last_err_body = err_body
                    last_status = upstream_resp.status_code
                    telemetry_writer.record_error_log(
                        ch, current_model, upstream_resp.status_code, err_body.decode("utf-8", errors="ignore")
                    )
                    if upstream_resp.status_code == 413:
                        # Payload too large for this model/tier: jump directly to model failover without penalizing the key
                        break
                    key_rotator.mark_key_failure(ch["id"], upstream_resp.status_code, retry_after_sec=retry_after)
                    continue

                if upstream_resp.status_code != 200:
                    err_body = await upstream_resp.aread()
                    await upstream_resp.aclose()
                    key_rotator.release_channel_quota(lease_id)
                    if row_id:
                        smart_router.update_routing_outcome(row_id, "error")
                    return Response(
                        content=err_body,
                        status_code=upstream_resp.status_code,
                        media_type="application/json",
                        headers={"X-MDD-Gateway": "v3.0-direct"},
                    )

                key_rotator.mark_key_success(ch["id"])
                session_engine.record_session_success(session_id, current_model, ch["id"])
                if row_id:
                    smart_router.update_routing_outcome(row_id, "success")

                async def event_stream(resp=upstream_resp, channel=ch, model_name=current_model, t0=t_req, lid=lease_id):
                    first_recorded = False
                    p_toks = 0
                    c_toks = 0
                    sse_buf = b""
                    is_gemini = channel.get("type") == 24
                    try:
                        async for chunk in resp.aiter_bytes():
                            if not first_recorded:
                                smart_router.record_success(model_name, (time.monotonic() - t0) * 1000.0)
                                first_recorded = True
                            usage = telemetry_writer.extract_usage_from_sse_chunk(chunk)
                            if usage:
                                p_toks, c_toks = usage
                            if is_gemini and b"thought_signature" in (sse_buf + chunk):
                                sse_buf += chunk
                                while b"\n" in sse_buf:
                                    line, sse_buf = sse_buf.split(b"\n", 1)
                                    line_s = line.strip()
                                    if line_s.startswith(b"data: ") and line_s != b"data: [DONE]":
                                        try:
                                            upstream_client.extract_thought_signatures_from_obj(
                                                json.loads(line_s[6:])
                                            )
                                        except Exception:
                                            pass
                            elif is_gemini:
                                sse_buf = chunk.rsplit(b"\n", 1)[-1] if b"\n" in chunk else (sse_buf + chunk)[-4096:]
                            yield chunk
                    except Exception:
                        if not first_recorded:
                            smart_router.record_failure(model_name, 502)
                    finally:
                        elapsed = time.monotonic() - t0
                        if not first_recorded:
                            smart_router.record_success(model_name, elapsed * 1000.0)
                        key_rotator.commit_channel_quota(lid, p_toks + c_toks)
                        telemetry_writer.record_request_log(model_name, channel, p_toks, c_toks, elapsed, True, token_name=token_name)
                        await resp.aclose()

                return StreamingResponse(
                    event_stream(),
                    media_type="text/event-stream",
                    headers={
                        "Cache-Control": "no-cache",
                        "Connection": "keep-alive",
                        "X-Accel-Buffering": "no",
                        "X-MDD-Gateway": "v3.0-direct",
                        "X-MDD-Model": current_model,
                        "X-MDD-Original-Model": original_model,
                        "X-MDD-Channel": ch["name"],
                        "X-MDD-Session": session_id,
                        "X-MDD-Context-Saved": str(opt_stats["chars_saved"]),
                    },
                )

            # Non-Streaming
            try:
                body, status = await upstream_client.send_non_stream_direct(client, ch, clean_payload)
            except Exception as exc:
                key_rotator.release_channel_quota(lease_id)
                key_rotator.mark_key_failure(ch["id"], 502)
                telemetry_writer.record_error_log(ch, current_model, 502, str(exc))
                last_status = 502
                continue

            if _should_retry(status):
                key_rotator.release_channel_quota(lease_id)
                last_err_body = body
                last_status = status
                telemetry_writer.record_error_log(
                    ch, current_model, status, body.decode("utf-8", errors="ignore")
                )
                if status == 413:
                    break
                key_rotator.mark_key_failure(ch["id"], status)
                continue

            elapsed = time.monotonic() - t_req
            if status == 200:
                if ch.get("type") == 24:
                    upstream_client.extract_thought_signatures_from_body(body)
                body = stream_normalizer.repair_non_stream_body(body)
                key_rotator.mark_key_success(ch["id"])
                session_engine.record_session_success(session_id, current_model, ch["id"])
                smart_router.record_success(current_model, elapsed * 1000.0)
                adaptive_engine.release_channel(ch["id"], current_model, 200, elapsed * 1000.0)
                p_toks, c_toks = telemetry_writer.extract_usage_from_body(body)
                key_rotator.commit_channel_quota(lease_id, p_toks + c_toks)
                telemetry_writer.record_request_log(current_model, ch, p_toks, c_toks, elapsed, False, token_name=token_name)
                if ckey:
                    _cache_set(ckey, body, current_model)
            else:
                key_rotator.release_channel_quota(lease_id)

            if row_id:
                smart_router.update_routing_outcome(row_id, "success" if status == 200 else "error")

            return Response(
                content=body,
                status_code=status,
                media_type="application/json",
                headers={
                    "X-MDD-Gateway": "v3.0-direct",
                    "X-MDD-Cache": "MISS",
                    "X-MDD-Model": current_model,
                    "X-MDD-Original-Model": original_model,
                    "X-MDD-Channel": ch["name"],
                    "X-MDD-Session": session_id,
                    "X-MDD-Context-Saved": str(opt_stats["chars_saved"]),
                },
            )

        # All tried keys for this model failed with retryable status
        smart_router.record_failure(current_model, last_status)

    if row_id:
        smart_router.update_routing_outcome(row_id, "all_failed")

    return JSONResponse(
        status_code=last_status or 503,
        content={
            "error": {
                "message": last_err_body.decode("utf-8", errors="ignore")[:300] or "All upstream models/keys failed",
                "type": "upstream_error",
                "model_attempted": current_model,
            }
        },
        headers={"X-MDD-Gateway": "v3.0-direct"},
    )
