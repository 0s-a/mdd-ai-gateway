"""
Unified Upstream Execution Dispatcher.
Consolidates quota leasing, AIMD concurrency acquisition, output capping,
inline HTTP-200 error detection, header learning, and correlated telemetry logging.
"""

import asyncio
import time
from dataclasses import dataclass

from app.core import (
    adaptive_engine,
    key_rotator,
    logging_setup,
    providers,
    quota_tracker,
    smart_router,
    stream_normalizer,
    telemetry_writer,
    upstream_client,
)

RETRYABLE_STATUS_CODES: frozenset[int] = frozenset({401, 403, 413, 429, 500, 502, 503, 504})


@dataclass
class ExecutionResult:
    ok: bool
    status_code: int
    body: bytes
    headers: dict
    elapsed_sec: float
    prompt_tokens: int = 0
    completion_tokens: int = 0
    retryable: bool = False
    inline_error: bool = False
    is_413: bool = False


def parse_retry_after(headers) -> float | None:
    raw = headers.get("retry-after") if headers else None
    if not raw:
        return None
    try:
        return float(str(raw).strip())
    except Exception:
        return None


def should_retry_status(status_code: int) -> bool:
    return status_code in RETRYABLE_STATUS_CODES


def apply_output_cap(payload: dict, channel: dict, model_id: str) -> dict:
    cap = quota_tracker.get_model_output_cap(channel, model_id)
    if not cap or cap <= 0:
        return payload
    out = dict(payload)
    cur_mt = out.get("max_tokens")
    cur_mct = out.get("max_completion_tokens")
    if isinstance(cur_mt, int):
        out["max_tokens"] = min(cur_mt, cap)
    elif isinstance(cur_mct, int):
        out["max_completion_tokens"] = min(cur_mct, cap)
    else:
        out["max_tokens"] = cap
    return out


async def execute_non_stream_attempt(
    client,
    channel: dict,
    model_id: str,
    payload: dict,
    *,
    est_tokens: int = 0,
    timeout: float = 25.0,
    token_name: str = "",
    token_id: int | None = None,
    requested_model: str = "",
    request_id: str = "",
    log_request: bool = True,
    log_error: bool = True,
    update_router_stats: bool = True,
) -> ExecutionResult:
    """Executes one non-streaming upstream attempt with full quota, AIMD, inline-error, and telemetry handling."""
    t_req = time.monotonic()
    req_id = request_id or logging_setup.get_request_id()
    lease_id = key_rotator.reserve_channel_quota(
        channel["id"],
        est_tokens=est_tokens,
        model_id=model_id,
        quota_scope=channel.get("quota_scope"),
        provider_type=channel.get("type", 0),
    )
    adaptive_engine.acquire_channel(channel["id"], model=model_id)
    send_payload = apply_output_cap({**payload, "model": model_id, "stream": False}, channel, model_id)
    resp_headers: dict = {}

    try:
        body, status = await upstream_client.send_non_stream_direct(
            client,
            channel,
            send_payload,
            timeout=timeout,
            out_headers=resp_headers,
        )
    except asyncio.CancelledError:
        key_rotator.release_channel_quota(lease_id)
        adaptive_engine.cancel_channel(channel["id"], model=model_id)
        raise
    except Exception as exc:
        elapsed = time.monotonic() - t_req
        err_status = upstream_client.exception_status_code(exc)
        err_msg = upstream_client.format_upstream_exception(exc)
        err_cls = "TIMEOUT" if err_status == 504 else "TRANSPORT_ERROR"
        key_rotator.release_channel_quota(lease_id)
        adaptive_engine.release_channel(channel["id"], model_id, err_status)
        key_rotator.mark_key_failure(
            channel["id"],
            err_status,
            model_id=model_id,
            body=err_msg,
            provider_type=channel.get("type", 0),
            quota_scope=channel.get("quota_scope"),
        )
        if log_error:
            await telemetry_writer.record_error_log_async(
                channel,
                model_id,
                err_status,
                err_msg,
                request_id=req_id,
                error_class=err_cls,
                is_terminal=False,
                stage="non_stream",
                duration_ms=round(elapsed * 1000.0, 1),
            )
        return ExecutionResult(
            ok=False,
            status_code=err_status,
            body=err_msg.encode("utf-8"),
            headers=resp_headers,
            elapsed_sec=elapsed,
            retryable=True,
        )

    elapsed = time.monotonic() - t_req

    if should_retry_status(status):
        key_rotator.release_channel_quota(lease_id)
        adaptive_engine.release_channel(channel["id"], model_id, status)
        err_cls = (
            "TIMEOUT"
            if status == 504
            else (
                providers.classify_upstream_error(channel.get("type", 0), status, body).get("error_class")
                or "UPSTREAM_ERROR"
            )
        )
        if log_error:
            await telemetry_writer.record_error_log_async(
                channel,
                model_id,
                status,
                body.decode("utf-8", errors="ignore"),
                request_id=req_id,
                error_class=err_cls,
                is_terminal=False,
                stage="non_stream",
                duration_ms=round(elapsed * 1000.0, 1),
            )
        if status == 413:
            quota_tracker.record_error(
                channel["id"],
                channel.get("type", 0),
                model_id,
                413,
                body=body,
                headers=resp_headers,
                quota_scope=channel.get("quota_scope"),
            )
            return ExecutionResult(
                ok=False,
                status_code=status,
                body=body,
                headers=resp_headers,
                elapsed_sec=elapsed,
                retryable=True,
                is_413=True,
            )
        key_rotator.mark_key_failure(
            channel["id"],
            status,
            retry_after_sec=parse_retry_after(resp_headers),
            model_id=model_id,
            body=body,
            headers=resp_headers,
            provider_type=channel.get("type", 0),
            quota_scope=channel.get("quota_scope"),
        )
        return ExecutionResult(
            ok=False,
            status_code=status,
            body=body,
            headers=resp_headers,
            elapsed_sec=elapsed,
            retryable=True,
        )

    inline_err = stream_normalizer.extract_inline_error(body) if status == 200 else None
    if inline_err is not None:
        in_code, in_body = inline_err
        key_rotator.release_channel_quota(lease_id)
        adaptive_engine.release_channel(channel["id"], model_id, in_code)
        err_cls = providers.classify_upstream_error(channel.get("type", 0), in_code, in_body).get(
            "error_class", "INLINE_ERROR"
        )
        if log_error:
            await telemetry_writer.record_error_log_async(
                channel,
                model_id,
                in_code,
                in_body.decode("utf-8", errors="ignore"),
                request_id=req_id,
                error_class=err_cls,
                is_terminal=False,
                stage="non_stream_inline",
                duration_ms=round(elapsed * 1000.0, 1),
            )
        key_rotator.mark_key_failure(
            channel["id"],
            in_code,
            retry_after_sec=parse_retry_after(resp_headers),
            model_id=model_id,
            body=in_body,
            headers=resp_headers,
            provider_type=channel.get("type", 0),
            quota_scope=channel.get("quota_scope"),
        )
        return ExecutionResult(
            ok=False,
            status_code=in_code,
            body=in_body,
            headers=resp_headers,
            elapsed_sec=elapsed,
            retryable=True,
            inline_error=True,
        )

    if status == 200:
        if channel.get("type") == 24:
            upstream_client.extract_thought_signatures_from_body(body)
        body = stream_normalizer.repair_non_stream_body(body)
        if resp_headers:
            quota_tracker.record_response_headers(
                channel["id"],
                channel.get("type", 0),
                model_id,
                resp_headers,
                quota_scope=channel.get("quota_scope"),
            )
        key_rotator.mark_key_success(
            channel["id"],
            model_id=model_id,
            quota_scope=channel.get("quota_scope"),
            provider_type=channel.get("type", 0),
        )
        adaptive_engine.release_channel(channel["id"], model_id, 200, elapsed * 1000.0)
        p_toks, c_toks = telemetry_writer.extract_usage_from_body(body)
        key_rotator.commit_channel_quota(lease_id, p_toks + c_toks)
        if update_router_stats:
            smart_router.record_success(model_id, elapsed * 1000.0)
        if log_request:
            await telemetry_writer.record_request_log_async(
                model_id,
                channel,
                p_toks,
                c_toks,
                elapsed,
                False,
                token_name=token_name,
                token_id=token_id,
                request_id=req_id,
                requested_model=requested_model,
                ttft_ms=round(elapsed * 1000.0, 1),
                status_code=200,
                outcome="ok",
            )
        return ExecutionResult(
            ok=True,
            status_code=200,
            body=body,
            headers=resp_headers,
            elapsed_sec=elapsed,
            prompt_tokens=p_toks,
            completion_tokens=c_toks,
        )

    key_rotator.release_channel_quota(lease_id)
    adaptive_engine.release_channel(channel["id"], model_id, status)
    if log_error:
        err_cls = providers.classify_upstream_error(channel.get("type", 0), status, body).get(
            "error_class", "CLIENT_ERROR"
        )
        await telemetry_writer.record_error_log_async(
            channel,
            model_id,
            status,
            body.decode("utf-8", errors="ignore"),
            request_id=req_id,
            error_class=err_cls or "CLIENT_ERROR",
            is_terminal=True,
            stage="non_stream",
            duration_ms=round(elapsed * 1000.0, 1),
        )
    return ExecutionResult(
        ok=False,
        status_code=status,
        body=body,
        headers=resp_headers,
        elapsed_sec=elapsed,
        retryable=False,
    )
