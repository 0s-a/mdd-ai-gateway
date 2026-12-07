"""
Standalone OpenAI-Compatible API (/v1/models, /v1/chat/completions, /v1/health)
Dispatches directly to Google Gemini, Groq Cloud, and OpenRouter using
KeyRotator (per-key Round-Robin + isolation), SmartRouter (mdd-auto),
Short-TTL Response Cache, and native SQLite telemetry logging.
"""

import asyncio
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
    quota_tracker,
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
_REQUEST_BUDGET_STREAM_SEC = 120.0
_REQUEST_BUDGET_NON_STREAM_SEC = 75.0
_MAX_CHANNELS_PER_MODEL = 4
_MIN_BUDGET_REMAINING_SEC = 3.0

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


def _apply_output_cap(payload: dict, channel: dict, model_id: str) -> dict:
    cap = quota_tracker.get_model_output_cap(channel, model_id)
    if not cap or cap <= 0:
        return payload
    out = dict(payload)
    cur = out.get("max_tokens")
    out["max_tokens"] = min(int(cur), cap) if isinstance(cur, int) else cap
    return out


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


def _build_sse_stream(
    resp,
    channel: dict,
    model_name: str,
    t0: float,
    lease_id: str,
    token_name: str,
    first_chunk: bytes | None = None,
    ait=None,
    first_ttft_ms: float | None = None,
):
    async def _gen():
        is_gemini = channel.get("type") == 24
        proc = stream_normalizer.SSEStreamProcessor(
            is_gemini=is_gemini,
            on_thought_obj=upstream_client.extract_thought_signatures_from_obj,
        )
        first_recorded = first_ttft_ms is not None
        ttft_ms = first_ttft_ms
        stream_failed = False
        stream_cancelled = False
        err_status = 502
        try:
            if first_chunk is not None:
                out = proc.feed(first_chunk)
                if out:
                    yield out
            iterator = ait if ait is not None else resp.aiter_bytes()
            async for chunk in iterator:
                if not first_recorded and chunk and chunk.strip():
                    ttft_ms = (time.monotonic() - t0) * 1000.0
                    smart_router.record_success(model_name, ttft_ms)
                    first_recorded = True
                out = proc.feed(chunk)
                if out:
                    yield out
            tail = proc.flush()
            if tail:
                yield tail
        except asyncio.CancelledError:
            stream_cancelled = True
            raise
        except Exception as exc:
            stream_failed = True
            err_status = upstream_client.exception_status_code(exc)
            err_text = upstream_client.format_upstream_exception(exc)
            if not first_recorded:
                smart_router.record_failure(model_name, err_status)
            telemetry_writer.record_error_log(channel, model_name, err_status, err_text)
            key_rotator.mark_key_failure(
                channel["id"],
                err_status,
                model_id=model_name,
                body=err_text,
                provider_type=channel.get("type", 0),
                quota_scope=channel.get("quota_scope"),
            )
        finally:
            elapsed = time.monotonic() - t0
            if stream_cancelled and not first_recorded:
                key_rotator.release_channel_quota(lease_id)
                adaptive_engine.cancel_channel(channel["id"])
            elif proc.inline_error is not None:
                in_code, in_body = proc.inline_error
                key_rotator.release_channel_quota(lease_id)
                adaptive_engine.release_channel(channel["id"], model_name, in_code)
                telemetry_writer.record_error_log(channel, model_name, in_code, in_body)
                key_rotator.mark_key_failure(
                    channel["id"],
                    in_code,
                    model_id=model_name,
                    body=in_body,
                    provider_type=channel.get("type", 0),
                    quota_scope=channel.get("quota_scope"),
                )
            elif stream_failed:
                key_rotator.release_channel_quota(lease_id)
                adaptive_engine.release_channel(channel["id"], model_name, err_status)
            else:
                if not first_recorded:
                    ttft_ms = elapsed * 1000.0
                    smart_router.record_success(model_name, ttft_ms)
                p_toks, c_toks = proc.prompt_tokens, proc.completion_tokens
                key_rotator.commit_channel_quota(lease_id, p_toks + c_toks)
                adaptive_engine.release_channel(channel["id"], model_name, 200, ttft_ms)
                telemetry_writer.record_request_log(
                    model_name, channel, p_toks, c_toks, elapsed, True, token_name=token_name
                )
            try:
                await resp.aclose()
            except Exception:
                pass

    return _gen()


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
    wants_json = bool(
        isinstance(clean_payload.get("response_format"), dict)
        and clean_payload["response_format"].get("type") in ("json_object", "json_schema")
    )
    has_vision = smart_router._has_vision_input(clean_payload.get("messages", []))
    pool_mode = _detect_pool_mode(request, token_name)

    session_id = session_engine.derive_session_id(
        request.headers, clean_payload.get("messages", []), token_name=token_name
    )
    turn_count = session_engine.get_session_turn_count(session_id)
    tools_raw = clean_payload.get("tools") or []
    tools_chars = len(json.dumps(tools_raw, ensure_ascii=False)) if tools_raw else 0
    msgs_chars = len(json.dumps(clean_payload.get("messages", []), ensure_ascii=False))
    est_tokens = max(32, (msgs_chars + tools_chars) // 4)

    opt_msgs, opt_stats = context_optimizer.optimize_context(
        clean_payload.get("messages", []),
        est_tokens=est_tokens,
        turn_count=turn_count,
    )
    if opt_stats["pruned_count"] > 0:
        clean_payload = {**clean_payload, "messages": opt_msgs}
        msgs_chars = len(json.dumps(opt_msgs, ensure_ascii=False))
        est_tokens = max(32, (msgs_chars + tools_chars) // 4)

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
    req_start = time.monotonic()
    req_budget = _REQUEST_BUDGET_STREAM_SEC if is_stream else _REQUEST_BUDGET_NON_STREAM_SEC
    budget_exhausted = False

    for attempt in range(MAX_FAILOVER_RETRIES + 1):
        remaining_budget = req_budget - (time.monotonic() - req_start)
        if remaining_budget <= _MIN_BUDGET_REMAINING_SEC:
            log.warning(
                "[BudgetExhausted] %.1fs elapsed before model attempt %d (%s)",
                time.monotonic() - req_start,
                attempt,
                current_model,
            )
            if not last_err_body:
                last_status = 504
                last_err_body = b"Gateway request time budget exhausted"
            budget_exhausted = True
            break

        if attempt > 0:
            fallback = (
                smart_router.get_failover(
                    current_model,
                    exclude=tried_models,
                    has_tools=has_tools,
                    est_tokens=est_tokens,
                    wants_json=wants_json,
                    has_vision=has_vision,
                )
                or smart_router.pick_healthy_fallback(
                    exclude=tried_models,
                    has_tools=has_tools,
                    wants_json=wants_json,
                    has_vision=has_vision,
                    est_tokens=est_tokens,
                )
            )
            log.warning("[Failover] model %s -> %s", current_model, fallback)
            if row_id:
                smart_router.update_routing_outcome(row_id, "failover")
            current_model = fallback
            clean_payload = {**clean_payload, "model": current_model}
            sticky_channel_id = None

        tried_models.add(current_model)
        channels = key_rotator.get_healthy_channels_for_model(
            current_model,
            limit=_MAX_CHANNELS_PER_MODEL,
            pool_mode=pool_mode,
            preferred_channel_id=sticky_channel_id,
            est_tokens=est_tokens,
        )
        if not channels:
            log.warning("No active channels for model %s", current_model)
            continue

        channels = (
            [c for c in channels if adaptive_engine.has_concurrency_capacity(c["id"])]
            + [c for c in channels if not adaptive_engine.has_concurrency_capacity(c["id"])]
        )

        any_channel_failed = False

        # Try Staggered First-Chunk Hedged Racing for VIP streaming when >= 2 channels exist
        if is_stream and pool_mode == "vip" and len(channels) >= 2 and remaining_budget > 8.0:
            race_timeout = min(45.0, max(5.0, remaining_budget))
            race_res = await hedged_racer.race_first_chunk(
                client, channels[0], channels[1], clean_payload, est_tokens, attempt_timeout=race_timeout
            )
            failures = race_res.get("failures") or []
            failed_ids: set[int] = set()
            for fail in failures:
                f_ch = fail.get("ch")
                if not f_ch:
                    continue
                f_status = fail.get("status", 502)
                f_body = fail.get("err_body", b"")
                f_hdrs = fail.get("headers") or {}
                failed_ids.add(f_ch["id"])
                telemetry_writer.record_error_log(
                    f_ch, current_model, f_status, f_body.decode("utf-8", errors="ignore")
                )
                if f_status == 413:
                    quota_tracker.record_error(
                        f_ch["id"],
                        f_ch.get("type", 0),
                        current_model,
                        413,
                        body=f_body,
                        headers=f_hdrs,
                        quota_scope=f_ch.get("quota_scope"),
                    )
                elif _should_retry(f_status):
                    retry_after = _parse_retry_after(f_hdrs)
                    key_rotator.mark_key_failure(
                        f_ch["id"],
                        f_status,
                        retry_after_sec=retry_after,
                        model_id=current_model,
                        body=f_body,
                        headers=f_hdrs,
                        provider_type=f_ch.get("type", 0),
                        quota_scope=f_ch.get("quota_scope"),
                    )

            if race_res.get("ok"):
                win_ch = race_res["ch"]
                win_resp = race_res["resp"]
                win_ait = race_res["ait"]
                first_chunk = race_res["first_chunk"]
                win_lid = race_res["lease_id"]
                t0_win = race_res["t0"]
                ttft_ms = (time.monotonic() - t0_win) * 1000.0
                if race_res.get("headers"):
                    quota_tracker.record_response_headers(
                        win_ch["id"],
                        win_ch.get("type", 0),
                        current_model,
                        race_res["headers"],
                        quota_scope=win_ch.get("quota_scope"),
                    )
                key_rotator.mark_key_success(
                    win_ch["id"],
                    model_id=current_model,
                    quota_scope=win_ch.get("quota_scope"),
                    provider_type=win_ch.get("type", 0),
                )
                session_engine.record_session_success(session_id, current_model, win_ch["id"])
                smart_router.record_success(current_model, ttft_ms)
                if row_id:
                    smart_router.update_routing_outcome(row_id, "success")

                return StreamingResponse(
                    _build_sse_stream(
                        win_resp,
                        win_ch,
                        current_model,
                        t0_win,
                        win_lid,
                        token_name,
                        first_chunk=first_chunk,
                        ait=win_ait,
                        first_ttft_ms=ttft_ms,
                    ),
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
                any_channel_failed = True
                if not failures:
                    fail_ch = race_res.get("ch", channels[0])
                    st_code = race_res.get("status", 502)
                    f_body = race_res.get("err_body", b"")
                    f_hdrs = race_res.get("headers") or {}
                    failures = [race_res]
                    failed_ids.add(fail_ch["id"])
                    if st_code == 413:
                        quota_tracker.record_error(
                            fail_ch["id"],
                            fail_ch.get("type", 0),
                            current_model,
                            413,
                            body=f_body,
                            headers=f_hdrs,
                            quota_scope=fail_ch.get("quota_scope"),
                        )
                    elif _should_retry(st_code):
                        key_rotator.mark_key_failure(
                            fail_ch["id"],
                            st_code,
                            retry_after_sec=_parse_retry_after(f_hdrs),
                            model_id=current_model,
                            body=f_body,
                            headers=f_hdrs,
                            provider_type=fail_ch.get("type", 0),
                            quota_scope=fail_ch.get("quota_scope"),
                        )
                last_status = race_res.get("status", 502)
                last_err_body = race_res.get("err_body", b"")
                if any(f.get("status") == 413 for f in failures):
                    channels = []
                elif all(not _should_retry(f.get("status", 502)) for f in failures):
                    if row_id:
                        smart_router.update_routing_outcome(row_id, "error")
                    return Response(
                        content=last_err_body,
                        status_code=last_status,
                        media_type="application/json",
                        headers={"X-MDD-Gateway": "v3.0-direct"},
                    )
                else:
                    channels = [c for c in channels if c["id"] not in failed_ids]

        # Try remaining healthy rotated keys before model-level failover
        for ch in channels:
            remaining_budget = req_budget - (time.monotonic() - req_start)
            if remaining_budget <= _MIN_BUDGET_REMAINING_SEC:
                log.warning(
                    "[BudgetExhausted] %.1fs elapsed during channel loop (%s)",
                    time.monotonic() - req_start,
                    current_model,
                )
                if not last_err_body:
                    last_status = 504
                    last_err_body = b"Gateway request time budget exhausted"
                budget_exhausted = True
                break

            attempt_timeout = min(45.0 if is_stream else 25.0, max(5.0, remaining_budget))
            t_req = time.monotonic()
            lease_id = key_rotator.reserve_channel_quota(
                ch["id"],
                est_tokens=est_tokens,
                model_id=current_model,
                quota_scope=ch.get("quota_scope"),
                provider_type=ch.get("type", 0),
            )
            adaptive_engine.acquire_channel(ch["id"])
            send_payload = _apply_output_cap(clean_payload, ch, current_model)

            if is_stream:
                try:
                    upstream_resp = await upstream_client.send_stream_direct(
                        client, ch, send_payload, timeout=attempt_timeout
                    )
                except Exception as exc:
                    any_channel_failed = True
                    err_status = upstream_client.exception_status_code(exc)
                    err_msg = upstream_client.format_upstream_exception(exc)
                    key_rotator.release_channel_quota(lease_id)
                    adaptive_engine.release_channel(ch["id"], current_model, err_status)
                    key_rotator.mark_key_failure(
                        ch["id"],
                        err_status,
                        model_id=current_model,
                        body=err_msg,
                        provider_type=ch.get("type", 0),
                        quota_scope=ch.get("quota_scope"),
                    )
                    telemetry_writer.record_error_log(ch, current_model, err_status, err_msg)
                    last_status = err_status
                    last_err_body = err_msg.encode("utf-8")
                    continue

                if _should_retry(upstream_resp.status_code):
                    any_channel_failed = True
                    hdrs = dict(upstream_resp.headers)
                    retry_after = _parse_retry_after(hdrs)
                    err_body = await upstream_resp.aread()
                    await upstream_resp.aclose()
                    key_rotator.release_channel_quota(lease_id)
                    adaptive_engine.release_channel(ch["id"], current_model, upstream_resp.status_code)
                    last_err_body = err_body
                    last_status = upstream_resp.status_code
                    telemetry_writer.record_error_log(
                        ch, current_model, upstream_resp.status_code, err_body.decode("utf-8", errors="ignore")
                    )
                    if upstream_resp.status_code == 413:
                        quota_tracker.record_error(
                            ch["id"],
                            ch.get("type", 0),
                            current_model,
                            413,
                            body=err_body,
                            headers=hdrs,
                            quota_scope=ch.get("quota_scope"),
                        )
                        # Payload too large for this model/tier: jump directly to model failover without penalizing the key
                        break
                    key_rotator.mark_key_failure(
                        ch["id"],
                        upstream_resp.status_code,
                        retry_after_sec=retry_after,
                        model_id=current_model,
                        body=err_body,
                        headers=hdrs,
                        provider_type=ch.get("type", 0),
                        quota_scope=ch.get("quota_scope"),
                    )
                    continue

                if upstream_resp.status_code != 200:
                    err_body = await upstream_resp.aread()
                    await upstream_resp.aclose()
                    key_rotator.release_channel_quota(lease_id)
                    adaptive_engine.release_channel(ch["id"], current_model, upstream_resp.status_code)
                    if row_id:
                        smart_router.update_routing_outcome(row_id, "error")
                    return Response(
                        content=err_body,
                        status_code=upstream_resp.status_code,
                        media_type="application/json",
                        headers={"X-MDD-Gateway": "v3.0-direct"},
                    )

                quota_tracker.record_response_headers(
                    ch["id"],
                    ch.get("type", 0),
                    current_model,
                    upstream_resp.headers,
                    quota_scope=ch.get("quota_scope"),
                )
                key_rotator.mark_key_success(
                    ch["id"],
                    model_id=current_model,
                    quota_scope=ch.get("quota_scope"),
                    provider_type=ch.get("type", 0),
                )
                session_engine.record_session_success(session_id, current_model, ch["id"])
                if row_id:
                    smart_router.update_routing_outcome(row_id, "success")

                return StreamingResponse(
                    _build_sse_stream(upstream_resp, ch, current_model, t_req, lease_id, token_name),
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
            resp_headers: dict = {}
            try:
                body, status = await upstream_client.send_non_stream_direct(
                    client, ch, send_payload, timeout=attempt_timeout, out_headers=resp_headers
                )
            except Exception as exc:
                any_channel_failed = True
                err_status = upstream_client.exception_status_code(exc)
                err_msg = upstream_client.format_upstream_exception(exc)
                key_rotator.release_channel_quota(lease_id)
                adaptive_engine.release_channel(ch["id"], current_model, err_status)
                key_rotator.mark_key_failure(
                    ch["id"],
                    err_status,
                    model_id=current_model,
                    body=err_msg,
                    provider_type=ch.get("type", 0),
                    quota_scope=ch.get("quota_scope"),
                )
                telemetry_writer.record_error_log(ch, current_model, err_status, err_msg)
                last_status = err_status
                last_err_body = err_msg.encode("utf-8")
                continue

            if _should_retry(status):
                any_channel_failed = True
                key_rotator.release_channel_quota(lease_id)
                adaptive_engine.release_channel(ch["id"], current_model, status)
                last_err_body = body
                last_status = status
                telemetry_writer.record_error_log(
                    ch, current_model, status, body.decode("utf-8", errors="ignore")
                )
                if status == 413:
                    quota_tracker.record_error(
                        ch["id"],
                        ch.get("type", 0),
                        current_model,
                        413,
                        body=body,
                        headers=resp_headers,
                        quota_scope=ch.get("quota_scope"),
                    )
                    break
                key_rotator.mark_key_failure(
                    ch["id"],
                    status,
                    retry_after_sec=_parse_retry_after(resp_headers),
                    model_id=current_model,
                    body=body,
                    headers=resp_headers,
                    provider_type=ch.get("type", 0),
                    quota_scope=ch.get("quota_scope"),
                )
                continue

            elapsed = time.monotonic() - t_req
            inline_err = stream_normalizer.extract_inline_error(body) if status == 200 else None
            if inline_err is not None:
                in_code, in_body = inline_err
                any_channel_failed = True
                key_rotator.release_channel_quota(lease_id)
                adaptive_engine.release_channel(ch["id"], current_model, in_code)
                last_err_body = in_body
                last_status = in_code
                telemetry_writer.record_error_log(
                    ch, current_model, in_code, in_body.decode("utf-8", errors="ignore")
                )
                key_rotator.mark_key_failure(
                    ch["id"],
                    in_code,
                    retry_after_sec=_parse_retry_after(resp_headers),
                    model_id=current_model,
                    body=in_body,
                    headers=resp_headers,
                    provider_type=ch.get("type", 0),
                    quota_scope=ch.get("quota_scope"),
                )
                continue

            if status == 200:
                if ch.get("type") == 24:
                    upstream_client.extract_thought_signatures_from_body(body)
                body = stream_normalizer.repair_non_stream_body(body)
                if resp_headers:
                    quota_tracker.record_response_headers(
                        ch["id"],
                        ch.get("type", 0),
                        current_model,
                        resp_headers,
                        quota_scope=ch.get("quota_scope"),
                    )
                key_rotator.mark_key_success(
                    ch["id"],
                    model_id=current_model,
                    quota_scope=ch.get("quota_scope"),
                    provider_type=ch.get("type", 0),
                )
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
                adaptive_engine.release_channel(ch["id"], current_model, status)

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
        if any_channel_failed:
            smart_router.record_failure(current_model, last_status)
        if budget_exhausted:
            break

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
