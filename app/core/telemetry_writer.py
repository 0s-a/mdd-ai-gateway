"""
Direct Request & Error Telemetry Writer for mdd_gateway.db.
Replaces New-API log parsing with native SQLite inserts.
"""

import json
import logging
import time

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
) -> None:
    try:
        p_tok = int(prompt_tokens or 0)
        c_tok = int(completion_tokens or 0)
        with db_connection() as conn:
            conn.execute(
                """INSERT INTO logs
                   (model_name, channel_id, channel_name, token_name, prompt_tokens, completion_tokens, use_time, is_stream, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    model_name,
                    channel["id"] if channel else None,
                    channel["name"] if channel else "--",
                    token_name or "",
                    p_tok,
                    c_tok,
                    round(float(use_time_sec or 0.0), 3),
                    1 if is_stream else 0,
                    int(time.time()),
                ),
            )
            if token_name:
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
) -> None:
    try:
        with db_connection() as conn:
            conn.execute(
                """INSERT INTO error_logs
                   (channel_id, channel_name, model_name, status_code, message, created_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (
                    channel["id"] if channel else None,
                    channel["name"] if channel else "--",
                    model_name,
                    int(status_code),
                    (message or "")[:400],
                    int(time.time()),
                ),
            )
            conn.commit()
    except Exception as exc:
        log.warning("Failed to record error log: %s", exc)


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
