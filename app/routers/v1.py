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

from app.config import APP_VERSION
from app.core import (
    adaptive_engine,
    context_optimizer,
    council,
    execution,
    hedged_racer,
    key_rotator,
    logging_setup,
    providers,
    quota_tracker,
    registry,
    session_engine,
    settings_store,
    smart_router,
    stream_normalizer,
    telemetry_writer,
    upstream_client,
)
from app.core.database import db_connection
from app.core.sanitizer import sanitize_chat_payload

log = logging.getLogger("v1_router")

router = APIRouter(prefix="/v1", tags=["OpenAI Compatible API"])

_LAST_RESORT = "gemini-3.5-flash-lite"
MAX_FAILOVER_RETRIES = smart_router.MAX_FAILOVER_RETRIES
_REQUEST_BUDGET_STREAM_SEC = 120.0
_REQUEST_BUDGET_NON_STREAM_SEC = 75.0
_MODEL_BUDGET_STREAM_SEC = 42.0
_MODEL_BUDGET_NON_STREAM_SEC = 28.0
_STREAM_ATTEMPT_TIMEOUT_SEC = 20.0
_NON_STREAM_ATTEMPT_TIMEOUT_SEC = 18.0
_MAX_CHANNELS_PER_MODEL = 4
_MIN_BUDGET_REMAINING_SEC = 3.0
_MODEL_ALIASES: dict[str, str] = {"auto": "mdd-auto"}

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
        {
            "model": payload.get("model"),
            "messages": payload.get("messages"),
            "response_format": payload.get("response_format"),
            "max_tokens": payload.get("max_tokens"),
            "temperature": temp,
            "top_p": payload.get("top_p"),
            "reasoning_effort": payload.get("reasoning_effort"),
            "stop": payload.get("stop"),
        },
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


def _authenticate_client_token(request: Request, requested_model: str) -> tuple[bool, int | None, str, str]:
    """
    Validates client Bearer token against `api_tokens`.
    Returns (allowed, token_id, token_name, error_message).
    """
    auth = request.headers.get("authorization", "")
    raw_key = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
    require_strict = bool(settings_store.get_setting("require_valid_token"))

    if not raw_key:
        if require_strict:
            return False, None, "", "Missing API key"
        return True, None, "", ""

    with db_connection() as conn:
        row = conn.execute(
            "SELECT id, name, status, allowed_models FROM api_tokens WHERE key = ?",
            (raw_key,),
        ).fetchone()

    if not row:
        if require_strict:
            return False, None, "", "Invalid API key"
        return True, None, "", ""

    t_id, t_name, t_status, t_allowed = row
    if t_status != 1:
        return False, t_id, t_name, "API key is disabled"

    if t_allowed:
        allowed_set = {m.strip() for m in t_allowed.split(",") if m.strip()}
        norm_model = _MODEL_ALIASES.get(requested_model, requested_model)
        if allowed_set and requested_model not in allowed_set and norm_model not in allowed_set:
            return False, t_id, t_name, f"Model '{requested_model}' not allowed for this API key"

    return True, t_id, t_name, ""


@router.get("/health")
async def health():
    """Standalone gateway health check."""
    t0 = time.monotonic()
    active_channels = 0
    db_ok = False
    try:
        with db_connection() as conn:
            active_channels = conn.execute(
                "SELECT COUNT(*) FROM channels WHERE status = 1"
            ).fetchone()[0]
        db_ok = True
    except Exception:
        db_ok = False

    return JSONResponse({
        "status": "ok" if db_ok else "degraded",
        "version": APP_VERSION,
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
    raw_model = payload.get("model", "mdd-auto")
    req_model = _MODEL_ALIASES.get(raw_model, raw_model)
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
    return execution.should_retry_status(status_code)


def _classify_retry_error_class(channel_type: int, status_code: int, body: bytes) -> str:
    if status_code == 504:
        return "TIMEOUT"
    return providers.classify_upstream_error(channel_type, status_code, body).get("error_class") or "UPSTREAM_ERROR"


def _apply_output_cap(payload: dict, channel: dict, model_id: str) -> dict:
    return execution.apply_output_cap(payload, channel, model_id)


def _parse_retry_after(headers) -> float | None:
    return execution.parse_retry_after(headers)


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
    *,
    est_tokens: int = 0,
    token_id: int | None = None,
    request_id: str = "",
    requested_model: str = "",
    row_id: int = 0,
    failover_used: bool = False,
):
    req_id = request_id or logging_setup.get_request_id()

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
            telemetry_writer.record_error_log(
                channel,
                model_name,
                err_status,
                err_text,
                request_id=req_id,
                error_class="TIMEOUT" if err_status == 504 else "STREAM_ERROR",
                is_terminal=True,
                stage="stream_mid",
                duration_ms=round((time.monotonic() - t0) * 1000.0, 1),
            )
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
                adaptive_engine.cancel_channel(channel["id"], model=model_name)
                if row_id:
                    smart_router.update_routing_outcome(
                        row_id, "cancelled", failover_used=failover_used, final_model=model_name
                    )
            elif proc.inline_error is not None:
                in_code, in_body = proc.inline_error
                key_rotator.release_channel_quota(lease_id)
                adaptive_engine.release_channel(channel["id"], model_name, in_code)
                err_cls = providers.classify_upstream_error(channel.get("type", 0), in_code, in_body).get(
                    "error_class", "INLINE_ERROR"
                )
                telemetry_writer.record_error_log(
                    channel,
                    model_name,
                    in_code,
                    in_body,
                    request_id=req_id,
                    error_class=err_cls,
                    is_terminal=True,
                    stage="stream_inline",
                    duration_ms=round((time.monotonic() - t0) * 1000.0, 1),
                )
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
                usage_est = False
                if p_toks == 0 and c_toks == 0:
                    p_toks = max(0, int(est_tokens or 0))
                    c_toks = max(1, proc.output_chars // 4) if proc.output_chars > 0 else 0
                    usage_est = p_toks > 0 or c_toks > 0
                key_rotator.commit_channel_quota(lease_id, p_toks + c_toks)
                adaptive_engine.release_channel(channel["id"], model_name, 200, ttft_ms)
                out_label = "aborted" if stream_cancelled else "ok"
                log_kwargs = {
                    "token_name": token_name,
                    "token_id": token_id,
                    "request_id": req_id,
                    "requested_model": requested_model,
                    "ttft_ms": round(ttft_ms, 1) if ttft_ms is not None else None,
                    "status_code": 200,
                    "usage_estimated": usage_est,
                    "outcome": out_label,
                }
                if stream_cancelled:
                    telemetry_writer.record_request_log(
                        model_name, channel, p_toks, c_toks, elapsed, True, **log_kwargs
                    )
                else:
                    await telemetry_writer.record_request_log_async(
                        model_name, channel, p_toks, c_toks, elapsed, True, **log_kwargs
                    )
            try:
                await resp.aclose()
            except Exception:
                pass

    return _gen()


@router.post("/chat/completions")
async def chat_completions(request: Request):
    """Direct multi-provider chat completions with key rotation and failover."""
    req_id = getattr(request.state, "request_id", "") or logging_setup.get_request_id()
    try:
        raw_payload = await request.json()
    except Exception:
        await telemetry_writer.record_error_log_async(
            None,
            "unknown",
            400,
            "Invalid JSON body",
            request_id=req_id,
            error_class="INVALID_REQUEST",
            is_terminal=True,
            stage="validation",
        )
        return JSONResponse(
            status_code=400,
            content={"error": {"message": "Invalid JSON body", "type": "invalid_request_error"}},
        )

    clean_payload = sanitize_chat_payload(raw_payload)
    auth_res = _authenticate_client_token(request, clean_payload.get("model", "mdd-auto"))
    if len(auth_res) == 4:
        allowed, token_id, token_name, auth_err = auth_res
    else:
        allowed, token_name, auth_err = auth_res
        token_id = None
    if not allowed:
        await telemetry_writer.record_error_log_async(
            None,
            clean_payload.get("model", "mdd-auto"),
            401,
            auth_err,
            request_id=req_id,
            error_class="AUTH_ERROR",
            is_terminal=True,
            stage="auth",
        )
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
            req_orig_model = clean_payload.get("model", "mdd-auto")
            await telemetry_writer.record_request_log_async(
                c_model,
                None,
                0,
                0,
                0.001,
                False,
                token_name=token_name,
                token_id=token_id,
                request_id=req_id,
                requested_model=req_orig_model,
                ttft_ms=1.0,
                status_code=200,
                cache_hit=True,
                outcome="cache_hit",
                channel_name_override="Response Cache",
            )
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
    normalized_original = _MODEL_ALIASES.get(original_model, original_model)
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

    target_token_budget: int | None = None
    if normalized_original not in smart_router.VIRTUAL_PROFILES:
        spec = registry.get_model(normalized_original) or {}
        ch_candidates = key_rotator.get_channels_for_model(normalized_original, pool_mode=pool_mode)
        itpm_vals = [
            int(ml["itpm_limit"])
            for c in ch_candidates
            for ml in [(c.get("model_limits") or {}).get(normalized_original) or {}]
            if ml.get("itpm_limit")
        ]
        if itpm_vals:
            target_token_budget = max(itpm_vals)
        elif spec.get("context_window"):
            target_token_budget = int(spec["context_window"])

    opt_msgs, opt_stats = context_optimizer.optimize_context(
        clean_payload.get("messages", []),
        est_tokens=est_tokens,
        turn_count=turn_count,
        target_token_budget=target_token_budget,
    )
    if opt_stats["pruned_count"] > 0:
        clean_payload = {**clean_payload, "messages": opt_msgs}
        msgs_chars = len(json.dumps(opt_msgs, ensure_ascii=False))
        est_tokens = max(32, (msgs_chars + tools_chars) // 4)

    # Hybrid mdd-council for non-tool analytical requests
    if normalized_original == "mdd-council" and not has_tools and not is_stream:
        c_body, c_model = await council.run_hybrid_council(
            client,
            clean_payload,
            est_tokens,
            wants_json=wants_json,
            has_vision=has_vision,
            token_name=token_name or "OpenAI-Client",
        )
        if c_body is not None:
            return Response(
                content=c_body,
                status_code=200,
                media_type="application/json",
                headers={
                    "X-MDD-Gateway": "v3.0-direct",
                    "X-MDD-Model": c_model,
                    "X-MDD-Original-Model": original_model,
                    "X-MDD-Session": session_id,
                },
            )

    sticky_model, sticky_channel_id = session_engine.get_sticky_affinity(session_id)
    is_loop, escalated_model = session_engine.check_loop_escalation(
        session_id,
        clean_payload.get("messages", []),
        has_tools=has_tools,
        current_model=sticky_model,
        wants_json=wants_json,
        has_vision=has_vision,
        est_tokens=est_tokens,
    )
    if is_loop and escalated_model and normalized_original in smart_router.VIRTUAL_PROFILES:
        clean_payload = {**clean_payload, "model": escalated_model}
        row_id = smart_router.log_routing_decision(
            original_model,
            escalated_model,
            f"loop_breaker → {escalated_model}",
            est_tokens,
            has_tools,
            0.0,
            0.0,
            request_id=req_id,
        )
        sticky_channel_id = None
    else:
        clean_payload, row_id = await _resolve_model(clean_payload, client, sticky_model=sticky_model)

    current_model = clean_payload["model"]
    tried_models: set[str] = set()
    did_failover = False
    last_err_body = b""
    last_status = 503
    req_start = time.monotonic()
    req_budget = _REQUEST_BUDGET_STREAM_SEC if is_stream else _REQUEST_BUDGET_NON_STREAM_SEC
    budget_exhausted = False
    attempt_seq = 0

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
            if not fallback:
                log.warning("[Failover] no healthy fallback left after %s", tried_models)
                break
            log.warning("[Failover] model %s -> %s", current_model, fallback)
            did_failover = True
            current_model = fallback
            clean_payload = {**clean_payload, "model": current_model}
            sticky_channel_id = None
            if row_id:
                smart_router.update_routing_outcome(
                    row_id, "failover", failover_used=True, final_model=current_model
                )

        model_start = time.monotonic()
        is_last_attempt = attempt >= MAX_FAILOVER_RETRIES
        model_budget = (
            remaining_budget
            if is_last_attempt
            else min(remaining_budget, _MODEL_BUDGET_STREAM_SEC if is_stream else _MODEL_BUDGET_NON_STREAM_SEC)
        )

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
            [c for c in channels if adaptive_engine.has_concurrency_capacity(c["id"], model=current_model)]
            + [c for c in channels if not adaptive_engine.has_concurrency_capacity(c["id"], model=current_model)]
        )

        any_channel_failed = False

        # Try Staggered First-Chunk Hedged Racing for VIP streaming when >= 2 channels exist
        model_remaining = min(req_budget - (time.monotonic() - req_start), model_budget - (time.monotonic() - model_start))
        if is_stream and pool_mode == "vip" and len(channels) >= 2 and model_remaining > 8.0:
            race_cap = 30.0 if is_last_attempt else _STREAM_ATTEMPT_TIMEOUT_SEC
            race_timeout = min(race_cap, max(5.0, model_remaining))
            race_res = await hedged_racer.race_first_chunk(
                client, channels[0], channels[1], clean_payload, est_tokens, attempt_timeout=race_timeout
            )
            failures = race_res.get("failures") or []
            failed_ids: set[int] = set()
            for fail in failures:
                f_ch = fail.get("ch")
                if not f_ch:
                    continue
                attempt_seq += 1
                f_status = fail.get("status", 502)
                f_body = fail.get("err_body", b"")
                f_hdrs = fail.get("headers") or {}
                failed_ids.add(f_ch["id"])
                err_cls = _classify_retry_error_class(f_ch.get("type", 0), f_status, f_body)
                f_dur_ms = round((time.monotonic() - float(fail.get("t0") or model_start)) * 1000.0, 1)
                await telemetry_writer.record_error_log_async(
                    f_ch,
                    current_model,
                    f_status,
                    f_body.decode("utf-8", errors="ignore"),
                    request_id=req_id,
                    error_class=err_cls,
                    is_terminal=False,
                    stage="hedged_race",
                    duration_ms=f_dur_ms,
                )
                await telemetry_writer.record_attempt_async(
                    req_id,
                    attempt_seq,
                    "hedged_race",
                    current_model,
                    f_ch,
                    status_code=f_status,
                    error_class=err_cls,
                    outcome="error",
                    duration_ms=f_dur_ms,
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
                attempt_seq += 1
                session_engine.record_session_success(session_id, current_model, win_ch["id"])
                smart_router.record_success(current_model, ttft_ms)
                await telemetry_writer.record_attempt_async(
                    req_id,
                    attempt_seq,
                    "hedged_race",
                    current_model,
                    win_ch,
                    status_code=200,
                    outcome="ok",
                    ttft_ms=ttft_ms,
                    duration_ms=ttft_ms,
                )
                if row_id:
                    smart_router.update_routing_outcome(
                        row_id, "success", failover_used=did_failover, final_model=current_model
                    )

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
                        est_tokens=est_tokens,
                        token_id=token_id,
                        request_id=req_id,
                        requested_model=original_model,
                        row_id=row_id,
                        failover_used=did_failover,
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
                    attempt_seq += 1
                    fail_ch = race_res.get("ch", channels[0])
                    st_code = race_res.get("status", 502)
                    f_body = race_res.get("err_body", b"")
                    f_hdrs = race_res.get("headers") or {}
                    failures = [race_res]
                    failed_ids.add(fail_ch["id"])
                    err_cls = _classify_retry_error_class(fail_ch.get("type", 0), st_code, f_body)
                    f_dur_ms = round((time.monotonic() - float(race_res.get("t0") or model_start)) * 1000.0, 1)
                    await telemetry_writer.record_error_log_async(
                        fail_ch,
                        current_model,
                        st_code,
                        f_body.decode("utf-8", errors="ignore"),
                        request_id=req_id,
                        error_class=err_cls,
                        is_terminal=False,
                        stage="hedged_race",
                        duration_ms=f_dur_ms,
                    )
                    await telemetry_writer.record_attempt_async(
                        req_id,
                        attempt_seq,
                        "hedged_race",
                        current_model,
                        fail_ch,
                        status_code=st_code,
                        error_class=err_cls,
                        outcome="error",
                        duration_ms=f_dur_ms,
                    )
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
                    await telemetry_writer.mark_last_error_terminal_async(
                        req_id,
                        model_name=current_model,
                        status_code=last_status,
                        message=last_err_body.decode("utf-8", errors="ignore"),
                        error_class="CLIENT_ERROR",
                    )
                    if row_id:
                        smart_router.update_routing_outcome(
                            row_id, "error", failover_used=did_failover, final_model=current_model
                        )
                    return Response(
                        content=last_err_body,
                        status_code=last_status,
                        media_type="application/json",
                        headers={"X-MDD-Gateway": "v3.0-direct"},
                    )
                elif (
                    not is_last_attempt
                    and len(failures) >= 2
                    and all(f.get("status") in (503, 504) for f in failures)
                ):
                    log.warning(
                        "[FailoverEarly] %s hit %d concurrent 503/504 failures; skipping remaining channels",
                        current_model,
                        len(failures),
                    )
                    channels = []
                else:
                    channels = [c for c in channels if c["id"] not in failed_ids]

        # Try remaining healthy rotated keys before model-level failover
        for ch in channels:
            elapsed_req = time.monotonic() - req_start
            remaining_budget = req_budget - elapsed_req
            if remaining_budget <= _MIN_BUDGET_REMAINING_SEC:
                log.warning(
                    "[BudgetExhausted] %.1fs elapsed during channel loop (%s)",
                    elapsed_req,
                    current_model,
                )
                if not last_err_body:
                    last_status = 504
                    last_err_body = b"Gateway request time budget exhausted"
                budget_exhausted = True
                break

            model_remaining = min(remaining_budget, model_budget - (time.monotonic() - model_start))
            if model_remaining <= _MIN_BUDGET_REMAINING_SEC:
                log.warning(
                    "[ModelBudgetExhausted] %.1fs spent on %s; failing over to next model",
                    time.monotonic() - model_start,
                    current_model,
                )
                break

            attempt_cap = (30.0 if is_stream else 22.0) if is_last_attempt else (
                _STREAM_ATTEMPT_TIMEOUT_SEC if is_stream else _NON_STREAM_ATTEMPT_TIMEOUT_SEC
            )
            attempt_timeout = min(attempt_cap, max(5.0, model_remaining))
            t_req = time.monotonic()
            attempt_seq += 1

            if is_stream:
                lease_id = key_rotator.reserve_channel_quota(
                    ch["id"],
                    est_tokens=est_tokens,
                    model_id=current_model,
                    quota_scope=ch.get("quota_scope"),
                    provider_type=ch.get("type", 0),
                )
                adaptive_engine.acquire_channel(ch["id"], model=current_model)
                send_payload = _apply_output_cap(clean_payload, ch, current_model)
                try:
                    upstream_resp = await upstream_client.send_stream_direct(
                        client, ch, send_payload, timeout=attempt_timeout
                    )
                except Exception as exc:
                    any_channel_failed = True
                    err_status = upstream_client.exception_status_code(exc)
                    err_msg = upstream_client.format_upstream_exception(exc)
                    dur_ms = round((time.monotonic() - t_req) * 1000.0, 1)
                    err_cls = "TIMEOUT" if err_status == 504 else "TRANSPORT_ERROR"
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
                    await telemetry_writer.record_error_log_async(
                        ch,
                        current_model,
                        err_status,
                        err_msg,
                        request_id=req_id,
                        error_class=err_cls,
                        is_terminal=False,
                        stage="sequential",
                        duration_ms=dur_ms,
                    )
                    await telemetry_writer.record_attempt_async(
                        req_id,
                        attempt_seq,
                        "sequential",
                        current_model,
                        ch,
                        status_code=err_status,
                        error_class=err_cls,
                        outcome="error",
                        duration_ms=dur_ms,
                    )
                    last_status = err_status
                    last_err_body = err_msg.encode("utf-8")
                    continue

                if _should_retry(upstream_resp.status_code):
                    any_channel_failed = True
                    hdrs = dict(upstream_resp.headers)
                    retry_after = _parse_retry_after(hdrs)
                    err_body = await upstream_resp.aread()
                    await upstream_resp.aclose()
                    dur_ms = round((time.monotonic() - t_req) * 1000.0, 1)
                    key_rotator.release_channel_quota(lease_id)
                    adaptive_engine.release_channel(ch["id"], current_model, upstream_resp.status_code)
                    last_err_body = err_body
                    last_status = upstream_resp.status_code
                    err_cls = _classify_retry_error_class(
                        ch.get("type", 0), upstream_resp.status_code, err_body
                    )
                    await telemetry_writer.record_error_log_async(
                        ch,
                        current_model,
                        upstream_resp.status_code,
                        err_body.decode("utf-8", errors="ignore"),
                        request_id=req_id,
                        error_class=err_cls,
                        is_terminal=False,
                        stage="sequential",
                        duration_ms=dur_ms,
                    )
                    await telemetry_writer.record_attempt_async(
                        req_id,
                        attempt_seq,
                        "sequential",
                        current_model,
                        ch,
                        status_code=upstream_resp.status_code,
                        error_class=err_cls,
                        outcome="error",
                        duration_ms=dur_ms,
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
                    dur_ms = round((time.monotonic() - t_req) * 1000.0, 1)
                    key_rotator.release_channel_quota(lease_id)
                    adaptive_engine.release_channel(ch["id"], current_model, upstream_resp.status_code)
                    err_cls = providers.classify_upstream_error(
                        ch.get("type", 0), upstream_resp.status_code, err_body
                    ).get("error_class", "CLIENT_ERROR")
                    await telemetry_writer.record_error_log_async(
                        ch,
                        current_model,
                        upstream_resp.status_code,
                        err_body.decode("utf-8", errors="ignore"),
                        request_id=req_id,
                        error_class=err_cls or "CLIENT_ERROR",
                        is_terminal=True,
                        stage="sequential",
                        duration_ms=dur_ms,
                    )
                    await telemetry_writer.record_attempt_async(
                        req_id,
                        attempt_seq,
                        "sequential",
                        current_model,
                        ch,
                        status_code=upstream_resp.status_code,
                        error_class=err_cls or "CLIENT_ERROR",
                        outcome="error",
                        duration_ms=dur_ms,
                    )
                    if row_id:
                        smart_router.update_routing_outcome(
                            row_id, "error", failover_used=did_failover, final_model=current_model
                        )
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
                await telemetry_writer.record_attempt_async(
                    req_id,
                    attempt_seq,
                    "sequential",
                    current_model,
                    ch,
                    status_code=200,
                    outcome="ok",
                    duration_ms=round((time.monotonic() - t_req) * 1000.0, 1),
                )
                if row_id:
                    smart_router.update_routing_outcome(
                        row_id, "success", failover_used=did_failover, final_model=current_model
                    )

                return StreamingResponse(
                    _build_sse_stream(
                        upstream_resp,
                        ch,
                        current_model,
                        t_req,
                        lease_id,
                        token_name,
                        est_tokens=est_tokens,
                        token_id=token_id,
                        request_id=req_id,
                        requested_model=original_model,
                        row_id=row_id,
                        failover_used=did_failover,
                    ),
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

            # Non-Streaming via unified execution dispatcher
            res = await execution.execute_non_stream_attempt(
                client,
                ch,
                current_model,
                clean_payload,
                est_tokens=est_tokens,
                timeout=attempt_timeout,
                token_name=token_name,
                token_id=token_id,
                requested_model=original_model,
                request_id=req_id,
                log_request=True,
                log_error=True,
                update_router_stats=True,
            )
            await telemetry_writer.record_attempt_async(
                req_id,
                attempt_seq,
                "non_stream",
                current_model,
                ch,
                status_code=res.status_code,
                error_class="" if res.ok else ("TIMEOUT" if res.status_code == 504 else "UPSTREAM_ERROR"),
                outcome="ok" if res.ok else "error",
                duration_ms=round(res.elapsed_sec * 1000.0, 1),
            )
            if res.retryable:
                any_channel_failed = True
                last_status = res.status_code
                last_err_body = res.body
                if res.is_413:
                    break
                continue

            if not res.ok:
                if row_id:
                    smart_router.update_routing_outcome(
                        row_id, "error", failover_used=did_failover, final_model=current_model
                    )
                return Response(
                    content=res.body,
                    status_code=res.status_code,
                    media_type="application/json",
                    headers={"X-MDD-Gateway": "v3.0-direct"},
                )

            session_engine.record_session_success(session_id, current_model, ch["id"])
            if ckey:
                _cache_set(ckey, res.body, current_model)
            if row_id:
                smart_router.update_routing_outcome(
                    row_id, "success", failover_used=did_failover, final_model=current_model
                )

            return Response(
                content=res.body,
                status_code=200,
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
            session_engine.invalidate_session_sticky(session_id, current_model)
        if budget_exhausted:
            break

    if row_id:
        smart_router.update_routing_outcome(
            row_id, "all_failed", failover_used=did_failover, final_model=current_model
        )
    await telemetry_writer.mark_last_error_terminal_async(
        req_id,
        model_name=current_model,
        status_code=last_status or 503,
        message=last_err_body.decode("utf-8", errors="ignore"),
        error_class="TIMEOUT" if last_status == 504 else "UPSTREAM_ERROR",
    )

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
