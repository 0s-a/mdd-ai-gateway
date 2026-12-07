"""
Paginated & Filtered Logs, Errors, Smart-Router Decision Queries, and Request Tracing
backed by mdd_gateway.db (`channels`, `models_catalog`, `logs`, `error_logs`, `routing_log`).
"""

from datetime import datetime as _dt

from app.core import providers
from app.core.database import db_connection


def _resolve_provider_type_filter(provider: str) -> int | None:
    p = (provider or "").strip().lower()
    if not p or p == "all":
        return None
    aliases = {
        "gemini": 24,
        "google": 24,
        "google_gemini": 24,
        "google gemini": 24,
        "groq": 1,
        "groq cloud": 1,
        "openrouter": 20,
    }
    if p in aliases:
        return aliases[p]
    for pid, spec in providers.PROVIDERS.items():
        if p == spec.slug.lower() or p == spec.display_name.lower():
            return pid
    return None


_LOG_SORT_COLUMNS: dict[str, str] = {
    "id": "l.id",
    "time": "l.created_at",
    "prompt_tokens": "l.prompt_tokens",
    "completion_tokens": "l.completion_tokens",
    "total_tokens": "(l.prompt_tokens + l.completion_tokens)",
    "latency_sec": "l.use_time",
    "ttft_ms": "COALESCE(l.ttft_ms, 0)",
}


def get_recent_errors(limit: int = 15) -> list[dict]:
    """Reads recent upstream errors from error_logs table in mdd_gateway.db."""
    errors = []
    try:
        with db_connection() as conn:
            rows = conn.execute(
                """SELECT datetime(created_at, 'unixepoch', 'localtime'),
                          COALESCE(channel_name, '--'),
                          status_code,
                          message,
                          COALESCE(request_id, ''),
                          COALESCE(error_class, '')
                   FROM error_logs
                   ORDER BY id DESC
                   LIMIT ?""",
                (limit,),
            ).fetchall()
        for ts_str, ch_name, code, msg, req_id, err_cls in rows:
            errors.append({
                "time": ts_str,
                "channel": ch_name,
                "status_code": str(code),
                "message": msg,
                "request_id": req_id,
                "error_class": err_cls,
            })
    except Exception:
        pass
    return errors


def get_logs_paginated(
    page: int = 1,
    limit: int = 30,
    provider: str = "all",
    mode: str = "all",
    date_str: str | None = None,
    q: str = "",
    sort_by: str = "id",
    sort_dir: str = "desc",
) -> dict:
    """Paginated & filtered request logs from mdd_gateway.db using channel/catalog provider type."""
    page = max(1, int(page or 1))
    limit = max(10, min(100, int(limit or 30)))
    offset = (page - 1) * limit

    where_parts = ["1=1"]
    params: list = []

    ptype = _resolve_provider_type_filter(provider)
    if ptype is not None:
        where_parts.append("COALESCE(c.type, mc.provider_type) = ?")
        params.append(ptype)

    if mode == "stream":
        where_parts.append("l.is_stream = 1")
    elif mode == "standard":
        where_parts.append("l.is_stream = 0")
    elif mode == "cache":
        where_parts.append("l.cache_hit = 1")
    elif mode == "failover":
        where_parts.append("l.outcome = 'failover'")

    if date_str:
        try:
            dt_obj = _dt.strptime(date_str.strip(), "%Y-%m-%d")
            s_ts = int(dt_obj.timestamp())
            where_parts.append("l.created_at >= ? AND l.created_at < ?")
            params.extend([s_ts, s_ts + 86400])
        except ValueError:
            pass

    if q and q.strip():
        like = f"%{q.strip().lower()}%"
        where_parts.append(
            "(LOWER(l.model_name) LIKE ? OR LOWER(COALESCE(l.requested_model, '')) LIKE ? "
            "OR LOWER(COALESCE(l.channel_name, c.name, '')) LIKE ? OR LOWER(COALESCE(l.token_name, '')) LIKE ? "
            "OR LOWER(COALESCE(l.request_id, '')) LIKE ?)"
        )
        params.extend([like, like, like, like, like])

    where_sql = " AND ".join(where_parts)
    clean_sort = sort_by if sort_by in _LOG_SORT_COLUMNS else "id"
    order_col = _LOG_SORT_COLUMNS[clean_sort]
    clean_dir = "ASC" if str(sort_dir or "").strip().lower() == "asc" else "DESC"

    with db_connection() as conn:
        cur = conn.cursor()
        total_count, total_toks, avg_lat = cur.execute(
            f"""SELECT COUNT(*), COALESCE(SUM(l.prompt_tokens + l.completion_tokens), 0), COALESCE(AVG(l.use_time), 0)
                FROM logs l
                LEFT JOIN channels c ON l.channel_id = c.id
                LEFT JOIN models_catalog mc ON mc.model_id = l.model_name
                WHERE {where_sql}""",
            tuple(params),
        ).fetchone()

        rows = cur.execute(
            f"""SELECT datetime(l.created_at, 'unixepoch', 'localtime'),
                       l.model_name,
                       COALESCE(NULLIF(l.channel_name, ''), c.name, '--'),
                       COALESCE(l.token_name, ''),
                       l.prompt_tokens,
                       l.completion_tokens,
                       l.use_time,
                       l.is_stream,
                       COALESCE(l.request_id, ''),
                       COALESCE(l.requested_model, ''),
                       l.ttft_ms,
                       COALESCE(l.status_code, 200),
                       COALESCE(l.cache_hit, 0),
                       COALESCE(l.usage_estimated, 0),
                       COALESCE(l.outcome, 'ok')
                FROM logs l
                LEFT JOIN channels c ON l.channel_id = c.id
                LEFT JOIN models_catalog mc ON mc.model_id = l.model_name
                WHERE {where_sql}
                ORDER BY {order_col} {clean_dir}, l.id DESC
                LIMIT ? OFFSET ?""",
            tuple(params + [limit, offset]),
        ).fetchall()

    items = [
        {
            "time": r[0],
            "model": r[1] or "--",
            "channel": r[2] or "--",
            "token_name": r[3] or "--",
            "prompt_tokens": r[4],
            "completion_tokens": r[5],
            "total_tokens": r[4] + r[5],
            "latency_sec": round(r[6], 2),
            "is_stream": bool(r[7]),
            "request_id": r[8],
            "requested_model": r[9] or (r[1] or "--"),
            "ttft_ms": round(float(r[10]), 1) if r[10] is not None else None,
            "status_code": int(r[11] or 200),
            "cache_hit": bool(r[12]),
            "usage_estimated": bool(r[13]),
            "outcome": r[14] or "ok",
        }
        for r in rows
    ]

    total_pages = max(1, (total_count + limit - 1) // limit)
    return {
        "items": items,
        "total": total_count,
        "page": page,
        "limit": limit,
        "pages": total_pages,
        "sort": clean_sort,
        "dir": clean_dir.lower(),
        "summary": {
            "total_tokens": total_toks,
            "avg_latency_sec": round(avg_lat or 0.0, 2),
        },
    }


def get_errors_paginated(
    page: int = 1,
    limit: int = 30,
    code: str = "all",
    provider: str = "all",
    date_str: str | None = None,
    q: str = "",
    severity: str = "all",
) -> dict:
    """Paginated & filtered error logs with breakdown summary."""
    page = max(1, int(page or 1))
    limit = max(10, min(100, int(limit or 30)))
    offset = (page - 1) * limit

    where_parts = ["1=1"]
    params: list = []

    if code == "429":
        where_parts.append("e.status_code = 429")
    elif code == "5xx":
        where_parts.append("e.status_code >= 500 AND e.status_code < 600")
    elif code == "4xx":
        where_parts.append("e.status_code >= 400 AND e.status_code < 500")

    sev = (severity or "all").strip().lower()
    if sev == "terminal":
        where_parts.append("COALESCE(e.is_terminal, 0) = 1")
    elif sev == "recovered":
        where_parts.append("COALESCE(e.is_terminal, 0) = 0")

    ptype = _resolve_provider_type_filter(provider)
    if ptype is not None:
        where_parts.append("COALESCE(c.type, mc.provider_type) = ?")
        params.append(ptype)

    if date_str:
        try:
            dt_obj = _dt.strptime(date_str.strip(), "%Y-%m-%d")
            s_ts = int(dt_obj.timestamp())
            where_parts.append("e.created_at >= ? AND e.created_at < ?")
            params.extend([s_ts, s_ts + 86400])
        except ValueError:
            pass

    if q and q.strip():
        like = f"%{q.strip().lower()}%"
        where_parts.append(
            "(LOWER(COALESCE(e.model_name, '')) LIKE ? OR LOWER(COALESCE(e.channel_name, '')) LIKE ? "
            "OR LOWER(e.message) LIKE ? OR CAST(e.status_code AS TEXT) LIKE ? "
            "OR LOWER(COALESCE(e.request_id, '')) LIKE ? OR LOWER(COALESCE(e.error_class, '')) LIKE ?)"
        )
        params.extend([like, like, like, like, like, like])

    where_sql = " AND ".join(where_parts)

    with db_connection() as conn:
        cur = conn.cursor()
        total_count, rl_429, srv_5xx, cli_4xx, term_cnt, recov_cnt = cur.execute(
            f"""SELECT COUNT(*),
                       COALESCE(SUM(CASE WHEN e.status_code = 429 THEN 1 ELSE 0 END), 0),
                       COALESCE(SUM(CASE WHEN e.status_code >= 500 THEN 1 ELSE 0 END), 0),
                       COALESCE(SUM(CASE WHEN e.status_code >= 400 AND e.status_code < 500 AND e.status_code != 429 THEN 1 ELSE 0 END), 0),
                       COALESCE(SUM(CASE WHEN COALESCE(e.is_terminal, 0) = 1 THEN 1 ELSE 0 END), 0),
                       COALESCE(SUM(CASE WHEN COALESCE(e.is_terminal, 0) = 0 THEN 1 ELSE 0 END), 0)
                FROM error_logs e
                LEFT JOIN channels c ON e.channel_id = c.id
                LEFT JOIN models_catalog mc ON mc.model_id = e.model_name
                WHERE {where_sql}""",
            tuple(params),
        ).fetchone()

        rows = cur.execute(
            f"""SELECT e.id,
                       datetime(e.created_at, 'unixepoch', 'localtime'),
                       COALESCE(NULLIF(e.model_name, ''), '--'),
                       COALESCE(NULLIF(e.channel_name, ''), '--'),
                       e.status_code,
                       e.message,
                       COALESCE(e.request_id, ''),
                       COALESCE(e.error_class, ''),
                       COALESCE(e.is_terminal, 0),
                       COALESCE(e.stage, ''),
                       COALESCE(e.duration_ms, 0.0)
                FROM error_logs e
                LEFT JOIN channels c ON e.channel_id = c.id
                LEFT JOIN models_catalog mc ON mc.model_id = e.model_name
                WHERE {where_sql}
                ORDER BY e.id DESC
                LIMIT ? OFFSET ?""",
            tuple(params + [limit, offset]),
        ).fetchall()

    items = [
        {
            "id": r[0],
            "time": r[1],
            "model": r[2],
            "channel": r[3],
            "status_code": r[4],
            "message": r[5] or "--",
            "request_id": r[6],
            "error_class": r[7],
            "is_terminal": bool(r[8]),
            "stage": r[9],
            "duration_ms": round(float(r[10] or 0.0), 1),
        }
        for r in rows
    ]

    total_pages = max(1, (total_count + limit - 1) // limit)
    return {
        "items": items,
        "total": total_count,
        "page": page,
        "limit": limit,
        "pages": total_pages,
        "summary": {
            "total_errors": total_count,
            "rate_limits_429": rl_429,
            "server_5xx": srv_5xx,
            "client_4xx": cli_4xx,
            "terminal_errors": term_cnt,
            "recovered_errors": recov_cnt,
        },
    }


def get_routing_logs(
    page: int = 1,
    limit: int = 30,
    outcome: str = "all",
    provider: str = "all",
    date_str: str | None = None,
    q: str = "",
) -> dict:
    """Paginated & filtered smart-router decisions from routing_log."""
    page = max(1, int(page or 1))
    limit = max(10, min(150, int(limit or 30)))
    offset = (page - 1) * limit
    where_parts = ["1=1"]
    params: list = []

    if outcome == "failover":
        where_parts.append("(r.failover_used = 1 OR r.outcome = 'failover')")
    elif outcome == "direct":
        where_parts.append("(COALESCE(r.failover_used, 0) = 0 AND r.outcome IN ('direct', 'success', 'ok', 'stream_ok'))")
    elif outcome == "error":
        where_parts.append("r.outcome IN ('error', 'all_failed')")
    elif outcome == "cancelled":
        where_parts.append("r.outcome = 'cancelled'")
    elif outcome == "pending":
        where_parts.append("r.outcome = 'pending'")

    ptype = _resolve_provider_type_filter(provider)
    if ptype is not None:
        where_parts.append("mc.provider_type = ?")
        params.append(ptype)

    if date_str:
        try:
            dt_obj = _dt.strptime(date_str.strip(), "%Y-%m-%d")
            s_ts = int(dt_obj.timestamp())
            where_parts.append("r.ts >= ? AND r.ts < ?")
            params.extend([s_ts, s_ts + 86400])
        except ValueError:
            pass

    if q and q.strip():
        like = f"%{q.strip().lower()}%"
        where_parts.append(
            "(LOWER(r.requested) LIKE ? OR LOWER(r.resolved) LIKE ? OR LOWER(r.reason) LIKE ? "
            "OR LOWER(COALESCE(r.request_id, '')) LIKE ? OR LOWER(COALESCE(r.final_model, '')) LIKE ?)"
        )
        params.extend([like, like, like, like, like])

    where_sql = " AND ".join(where_parts)
    from_sql = (
        "FROM routing_log r "
        "LEFT JOIN models_catalog mc ON mc.model_id = COALESCE(NULLIF(r.final_model, ''), r.resolved)"
    )

    with db_connection() as conn:
        cur = conn.cursor()
        total_count, fo_cnt, err_cnt, avg_ms = cur.execute(
            f"""SELECT COUNT(*),
                       COALESCE(SUM(CASE WHEN r.failover_used = 1 OR r.outcome = 'failover' THEN 1 ELSE 0 END), 0),
                       COALESCE(SUM(CASE WHEN r.outcome IN ('error', 'all_failed') THEN 1 ELSE 0 END), 0),
                       COALESCE(AVG(r.decision_ms), 0)
                {from_sql}
                WHERE {where_sql}""",
            tuple(params),
        ).fetchone()

        rows = cur.execute(
            f"""SELECT r.id,
                       datetime(r.ts, 'unixepoch', 'localtime'),
                       r.requested,
                       r.resolved,
                       r.reason,
                       COALESCE(r.est_tokens, 0),
                       COALESCE(r.has_tools, 0),
                       COALESCE(r.decision_ms, 0),
                       COALESCE(r.outcome, 'direct'),
                       COALESCE(r.request_id, ''),
                       COALESCE(r.failover_used, 0),
                       COALESCE(NULLIF(r.final_model, ''), r.resolved)
                {from_sql}
                WHERE {where_sql}
                ORDER BY r.id DESC
                LIMIT ? OFFSET ?""",
            tuple(params + [limit, offset]),
        ).fetchall()

    items = [
        {
            "id": r[0],
            "time": r[1],
            "requested": r[2],
            "resolved": r[3],
            "reason": r[4],
            "est_tokens": r[5],
            "has_tools": bool(r[6]),
            "decision_ms": round(r[7], 2),
            "outcome": r[8],
            "request_id": r[9],
            "failover_used": bool(r[10]),
            "final_model": r[11],
        }
        for r in rows
    ]

    return {
        "items": items,
        "total": total_count,
        "page": page,
        "limit": limit,
        "pages": max(1, (total_count + limit - 1) // limit),
        "summary": {
            "total": total_count,
            "failovers": fo_cnt,
            "errors": err_cnt,
            "avg_decision_ms": round(float(avg_ms or 0.0), 2),
        },
    }


def get_request_trace(request_id: str) -> dict:
    """Returns full chronological routing, per-attempt spans, upstream error, and final outcome trace."""
    rid = (request_id or "").strip()
    if not rid:
        return {"request_id": "", "found": False, "routing": [], "attempts": [], "errors": [], "requests": []}

    with db_connection() as conn:
        cur = conn.cursor()
        routing_rows = cur.execute(
            """SELECT id, datetime(ts, 'unixepoch', 'localtime'), requested, resolved,
                      COALESCE(NULLIF(final_model, ''), resolved), reason,
                      COALESCE(est_tokens, 0), COALESCE(has_tools, 0),
                      COALESCE(decision_ms, 0), COALESCE(outcome, 'pending'),
                      COALESCE(failover_used, 0)
               FROM routing_log
               WHERE request_id = ?
               ORDER BY id ASC""",
            (rid,),
        ).fetchall()
        attempt_rows = cur.execute(
            """SELECT id, attempt_no, COALESCE(stage, ''), model_name,
                      COALESCE(NULLIF(channel_name, ''), '--'),
                      status_code, COALESCE(error_class, ''), COALESCE(outcome, ''),
                      ttft_ms, COALESCE(duration_ms, 0.0),
                      datetime(created_at, 'unixepoch', 'localtime')
               FROM request_attempts
               WHERE request_id = ?
               ORDER BY attempt_no ASC, id ASC""",
            (rid,),
        ).fetchall()
        error_rows = cur.execute(
            """SELECT id, datetime(created_at, 'unixepoch', 'localtime'),
                      COALESCE(NULLIF(channel_name, ''), '--'),
                      COALESCE(NULLIF(model_name, ''), '--'),
                      status_code, COALESCE(error_class, ''), message,
                      COALESCE(is_terminal, 0), COALESCE(stage, ''), COALESCE(duration_ms, 0.0)
               FROM error_logs
               WHERE request_id = ?
               ORDER BY id ASC""",
            (rid,),
        ).fetchall()
        req_rows = cur.execute(
            """SELECT l.id, datetime(l.created_at, 'unixepoch', 'localtime'),
                      COALESCE(NULLIF(l.requested_model, ''), l.model_name),
                      l.model_name,
                      COALESCE(NULLIF(l.channel_name, ''), c.name, '--'),
                      COALESCE(NULLIF(l.token_name, ''), 'anonymous'),
                      l.prompt_tokens, l.completion_tokens, l.use_time,
                      l.is_stream, l.ttft_ms, COALESCE(l.status_code, 200),
                      COALESCE(l.cache_hit, 0), COALESCE(l.usage_estimated, 0),
                      COALESCE(l.outcome, 'ok')
               FROM logs l
               LEFT JOIN channels c ON l.channel_id = c.id
               WHERE l.request_id = ?
               ORDER BY l.id ASC""",
            (rid,),
        ).fetchall()

    routing = [
        {
            "id": r[0],
            "time": r[1],
            "requested": r[2],
            "resolved": r[3],
            "final_model": r[4],
            "reason": r[5],
            "est_tokens": r[6],
            "has_tools": bool(r[7]),
            "decision_ms": round(r[8], 2),
            "outcome": r[9],
            "failover_used": bool(r[10]),
        }
        for r in routing_rows
    ]
    attempts = [
        {
            "id": r[0],
            "attempt_no": r[1],
            "stage": r[2],
            "model": r[3],
            "channel": r[4],
            "status_code": r[5],
            "error_class": r[6],
            "outcome": r[7],
            "ttft_ms": round(float(r[8]), 1) if r[8] is not None else None,
            "duration_ms": round(float(r[9] or 0.0), 1),
            "time": r[10],
        }
        for r in attempt_rows
    ]
    errors = [
        {
            "id": r[0],
            "time": r[1],
            "channel": r[2],
            "model": r[3],
            "status_code": r[4],
            "error_class": r[5],
            "message": r[6],
            "is_terminal": bool(r[7]),
            "stage": r[8],
            "duration_ms": round(float(r[9] or 0.0), 1),
        }
        for r in error_rows
    ]
    requests = [
        {
            "id": r[0],
            "time": r[1],
            "requested_model": r[2],
            "model": r[3],
            "channel": r[4],
            "token_name": r[5],
            "prompt_tokens": r[6],
            "completion_tokens": r[7],
            "total_tokens": r[6] + r[7],
            "latency_sec": round(r[8], 3),
            "is_stream": bool(r[9]),
            "ttft_ms": round(float(r[10]), 1) if r[10] is not None else None,
            "status_code": int(r[11] or 200),
            "cache_hit": bool(r[12]),
            "usage_estimated": bool(r[13]),
            "outcome": r[14],
        }
        for r in req_rows
    ]
    return {
        "request_id": rid,
        "found": bool(routing or attempts or errors or requests),
        "routing": routing,
        "attempts": attempts,
        "errors": errors,
        "requests": requests,
    }


def get_telemetry_stream_cursor() -> tuple[int, int, int]:
    """Returns latest (logs.id, error_logs.id, routing_log.id) watermarks."""
    with db_connection() as conn:
        l_id = conn.execute("SELECT COALESCE(MAX(id), 0) FROM logs").fetchone()[0] or 0
        e_id = conn.execute("SELECT COALESCE(MAX(id), 0) FROM error_logs").fetchone()[0] or 0
        r_id = conn.execute("SELECT COALESCE(MAX(id), 0) FROM routing_log").fetchone()[0] or 0
    return int(l_id), int(e_id), int(r_id)
