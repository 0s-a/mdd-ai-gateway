"""
Direct Request & Error Telemetry Writer for mdd_gateway.db.
Handles request/cache/error persistence, secret redaction, async thread offload,
accurate api_tokens counters, and multi-table retention pruning.
"""

import asyncio
import json
import logging
import time

from app.core import logging_setup, sanitizer
from app.core.database import db_connection

log = logging.getLogger("telemetry_writer")


def record_request_log(
    model_name: str,
    channel: dict | None,
    prompt_tokens: int,
    completion_tokens: int,
    use_time_sec: float,
    is_stream: bool,
    token_name: str = "",
    *,
    token_id: int | None = None,
    request_id: str = "",
    requested_model: str = "",
    ttft_ms: float | None = None,
    status_code: int = 200,
    cache_hit: bool = False,
    usage_estimated: bool = False,
    outcome: str = "ok",
    channel_name_override: str | None = None,
) -> None:
    try:
        p_tok = int(prompt_tokens or 0)
        c_tok = int(completion_tokens or 0)
        req_id = request_id or logging_setup.get_request_id()
        ch_id = channel["id"] if channel else None
        ch_name = channel_name_override if channel_name_override is not None else (channel["name"] if channel else "--")

        with db_connection() as conn:
            conn.execute(
                """INSERT INTO logs
                   (model_name, channel_id, channel_name, token_name, prompt_tokens, completion_tokens,
                    use_time, is_stream, created_at, request_id, requested_model, token_id,
                    ttft_ms, status_code, cache_hit, usage_estimated, outcome)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    model_name,
                    ch_id,
                    ch_name,
                    token_name or "",
                    p_tok,
                    c_tok,
                    round(float(use_time_sec or 0.0), 3),
                    1 if is_stream else 0,
                    int(time.time()),
                    req_id,
                    requested_model or "",
                    token_id,
                    round(float(ttft_ms), 1) if ttft_ms is not None else None,
                    int(status_code or 200),
                    1 if cache_hit else 0,
                    1 if usage_estimated else 0,
                    outcome or "ok",
                ),
            )
            if token_id is not None:
                conn.execute(
                    """UPDATE api_tokens
                       SET used_requests = used_requests + 1,
                           used_tokens = used_tokens + ?
                       WHERE id = ?""",
                    (p_tok + c_tok, int(token_id)),
                )
            elif token_name:
                conn.execute(
                    """UPDATE api_tokens
                       SET used_requests = used_requests + 1,
                           used_tokens = used_tokens + ?
                       WHERE name = ?""",
                    (p_tok + c_tok, token_name),
                )
            conn.commit()
    except Exception as exc:
        log.warning("Failed to record request log: %s", exc)


def record_error_log(
    channel: dict | None,
    model_name: str,
    status_code: int,
    message: str,
    *,
    request_id: str = "",
    error_class: str = "",
    is_terminal: bool = False,
    stage: str = "",
    duration_ms: float = 0.0,
) -> None:
    try:
        req_id = request_id or logging_setup.get_request_id()
        safe_msg = sanitizer._redact_secrets(str(message or ""))[:1200]
        with db_connection() as conn:
            conn.execute(
                """INSERT INTO error_logs
                   (channel_id, channel_name, model_name, status_code, message, created_at,
                    request_id, error_class, is_terminal, stage, duration_ms)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    channel["id"] if channel else None,
                    channel["name"] if channel else "--",
                    model_name,
                    int(status_code),
                    safe_msg,
                    int(time.time()),
                    req_id,
                    error_class or "",
                    1 if is_terminal else 0,
                    stage or "",
                    round(float(duration_ms or 0.0), 1),
                ),
            )
            conn.commit()
    except Exception as exc:
        log.warning("Failed to record error log: %s", exc)


def mark_last_error_terminal(
    request_id: str,
    *,
    model_name: str = "",
    status_code: int = 504,
    message: str = "",
    error_class: str = "UPSTREAM_ERROR",
) -> None:
    """Marks the latest error row for request_id as terminal (or inserts one if none exists)."""
    rid = (request_id or "").strip()
    if not rid:
        return
    try:
        with db_connection() as conn:
            row = conn.execute(
                "SELECT id FROM error_logs WHERE request_id = ? ORDER BY id DESC LIMIT 1",
                (rid,),
            ).fetchone()
            if row:
                conn.execute(
                    "UPDATE error_logs SET is_terminal = 1, stage = CASE WHEN stage = '' THEN 'terminal' ELSE stage END WHERE id = ?",
                    (row[0],),
                )
            else:
                safe_msg = sanitizer._redact_secrets(str(message or "All upstream models/keys failed"))[:1200]
                conn.execute(
                    """INSERT INTO error_logs
                       (channel_id, channel_name, model_name, status_code, message, created_at,
                        request_id, error_class, is_terminal, stage, duration_ms)
                       VALUES (NULL, '--', ?, ?, ?, ?, ?, ?, 1, 'terminal', 0.0)""",
                    (model_name or "--", int(status_code or 504), safe_msg, int(time.time()), rid, error_class or "UPSTREAM_ERROR"),
                )
            conn.commit()
    except Exception as exc:
        log.warning("Failed to mark terminal error: %s", exc)


def record_attempt(
    request_id: str,
    attempt_no: int,
    stage: str,
    model_name: str,
    channel: dict | None,
    *,
    status_code: int = 200,
    error_class: str = "",
    outcome: str = "ok",
    ttft_ms: float | None = None,
    duration_ms: float = 0.0,
) -> None:
    """Records a single per-channel execution span for the request waterfall timeline."""
    rid = (request_id or logging_setup.get_request_id() or "").strip()
    if not rid:
        return
    try:
        with db_connection() as conn:
            conn.execute(
                """INSERT INTO request_attempts
                   (request_id, attempt_no, stage, model_name, channel_id, channel_name,
                    status_code, error_class, outcome, ttft_ms, duration_ms, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    rid,
                    int(attempt_no or 1),
                    stage or "",
                    model_name or "",
                    channel["id"] if channel else None,
                    channel["name"] if channel else "--",
                    int(status_code or 0),
                    error_class or "",
                    outcome or "",
                    round(float(ttft_ms), 1) if ttft_ms is not None else None,
                    round(float(duration_ms or 0.0), 1),
                    int(time.time()),
                ),
            )
            conn.commit()
    except Exception as exc:
        log.warning("Failed to record attempt span: %s", exc)


async def record_request_log_async(*args, **kwargs) -> None:
    if not kwargs.get("request_id"):
        kwargs["request_id"] = logging_setup.get_request_id()
    await asyncio.to_thread(record_request_log, *args, **kwargs)


async def record_error_log_async(*args, **kwargs) -> None:
    if not kwargs.get("request_id"):
        kwargs["request_id"] = logging_setup.get_request_id()
    await asyncio.to_thread(record_error_log, *args, **kwargs)


async def mark_last_error_terminal_async(*args, **kwargs) -> None:
    await asyncio.to_thread(mark_last_error_terminal, *args, **kwargs)


async def record_attempt_async(*args, **kwargs) -> None:
    await asyncio.to_thread(record_attempt, *args, **kwargs)


def prune_old_records(
    log_days: int = 30,
    error_days: int | None = None,
    routing_days: int | None = None,
    sig_days: int = 7,
) -> dict:
    """Deletes expired rows across logs, error_logs, routing_log, and thought_signatures."""
    now_ts = int(time.time())
    l_days = max(1, int(log_days or 30))
    e_days = max(1, int(error_days if error_days is not None else min(l_days, 14)))
    r_days = max(1, int(routing_days if routing_days is not None else l_days))
    s_days = max(1, int(sig_days or 7))

    log_cutoff = now_ts - (l_days * 86400)
    err_cutoff = now_ts - (e_days * 86400)
    rt_cutoff = now_ts - (r_days * 86400)
    sig_cutoff = now_ts - (s_days * 86400)

    with db_connection() as conn:
        d_logs = conn.execute("DELETE FROM logs WHERE created_at < ?", (log_cutoff,)).rowcount or 0
        d_errs = conn.execute("DELETE FROM error_logs WHERE created_at < ?", (err_cutoff,)).rowcount or 0
        d_routing = conn.execute("DELETE FROM routing_log WHERE ts < ?", (rt_cutoff,)).rowcount or 0
        d_attempts = conn.execute("DELETE FROM request_attempts WHERE created_at < ?", (rt_cutoff,)).rowcount or 0
        d_sigs = conn.execute("DELETE FROM thought_signatures WHERE created_at < ?", (sig_cutoff,)).rowcount or 0
        conn.commit()

    return {
        "logs_deleted": d_logs,
        "errors_deleted": d_errs,
        "routing_deleted": d_routing,
        "attempts_deleted": d_attempts,
        "signatures_deleted": d_sigs,
        "deleted_rows": d_logs + d_errs + d_routing + d_attempts + d_sigs,
    }


def clear_all_logs() -> dict:
    """Deletes all telemetry rows across logs, error_logs, routing_log, and request_attempts."""
    with db_connection() as conn:
        d_logs = conn.execute("DELETE FROM logs").rowcount or 0
        d_errs = conn.execute("DELETE FROM error_logs").rowcount or 0
        d_routing = conn.execute("DELETE FROM routing_log").rowcount or 0
        d_attempts = conn.execute("DELETE FROM request_attempts").rowcount or 0
        conn.commit()
    return {
        "logs_deleted": d_logs,
        "errors_deleted": d_errs,
        "routing_deleted": d_routing,
        "attempts_deleted": d_attempts,
        "deleted_rows": d_logs + d_errs + d_routing + d_attempts,
    }


def extract_usage_from_body(body: bytes) -> tuple[int, int]:
    try:
        data = json.loads(body)
        usage = data.get("usage") or {}
        return int(usage.get("prompt_tokens", 0) or 0), int(usage.get("completion_tokens", 0) or 0)
    except Exception:
        return 0, 0


def extract_usage_from_sse_chunk(chunk: bytes) -> tuple[int, int] | None:
    """Best-effort extraction of `usage` from an SSE stream chunk."""
    try:
        text = chunk.decode("utf-8", errors="ignore")
        for line in text.splitlines():
            line = line.strip()
            if not line.startswith("data:") or line == "data: [DONE]":
                continue
            payload = line[5:].strip()
            if '"usage"' not in payload:
                continue
            obj = json.loads(payload)
            usage = obj.get("usage")
            if isinstance(usage, dict):
                return int(usage.get("prompt_tokens", 0) or 0), int(usage.get("completion_tokens", 0) or 0)
    except Exception:
        pass
    return None
