"""
Paginated & Filtered Logs, Errors, and Smart-Router Decision Queries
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


def get_recent_errors(limit: int = 15) -> list[dict]:
    """Reads recent upstream errors from error_logs table in mdd_gateway.db."""
    errors = []
    try:
        with db_connection() as conn:
            rows = conn.execute(
                """SELECT datetime(created_at, 'unixepoch', 'localtime'),
                          COALESCE(channel_name, '--'),
                          status_code,
                          message
                   FROM error_logs
                   ORDER BY id DESC
                   LIMIT ?""",
                (limit,),
            ).fetchall()
        for ts_str, ch_name, code, msg in rows:
            errors.append({
                "time": ts_str,
                "channel": ch_name,
                "status_code": str(code),
                "message": msg,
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
            "(LOWER(l.model_name) LIKE ? OR LOWER(COALESCE(l.channel_name, c.name, '')) LIKE ? OR LOWER(COALESCE(l.token_name, '')) LIKE ?)"
        )
        params.extend([like, like, like])

    where_sql = " AND ".join(where_parts)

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
                       l.is_stream
                FROM logs l
                LEFT JOIN channels c ON l.channel_id = c.id
                LEFT JOIN models_catalog mc ON mc.model_id = l.model_name
                WHERE {where_sql}
                ORDER BY l.id DESC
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
            "total_tokens": total_toks,
            "avg_latency_sec": round(avg_lat or 0.0, 2),
        },
    }


def get_errors_paginated(
    page: int = 1,
    limit: int = 30,
    code: str = "all",
    date_str: str | None = None,
    q: str = "",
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
            "(LOWER(COALESCE(e.model_name, '')) LIKE ? OR LOWER(COALESCE(e.channel_name, '')) LIKE ? OR LOWER(e.message) LIKE ? OR CAST(e.status_code AS TEXT) LIKE ?)"
        )
        params.extend([like, like, like, like])

    where_sql = " AND ".join(where_parts)

    with db_connection() as conn:
        cur = conn.cursor()
        total_count, rl_429, srv_5xx, cli_4xx = cur.execute(
            f"""SELECT COUNT(*),
                       COALESCE(SUM(CASE WHEN e.status_code = 429 THEN 1 ELSE 0 END), 0),
                       COALESCE(SUM(CASE WHEN e.status_code >= 500 THEN 1 ELSE 0 END), 0),
                       COALESCE(SUM(CASE WHEN e.status_code >= 400 AND e.status_code < 500 AND e.status_code != 429 THEN 1 ELSE 0 END), 0)
                FROM error_logs e
                WHERE {where_sql}""",
            tuple(params),
        ).fetchone()

        rows = cur.execute(
            f"""SELECT e.id,
                       datetime(e.created_at, 'unixepoch', 'localtime'),
                       COALESCE(NULLIF(e.model_name, ''), '--'),
                       COALESCE(NULLIF(e.channel_name, ''), '--'),
                       e.status_code,
                       e.message
                FROM error_logs e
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
        },
    }


def get_routing_logs(limit: int = 50, outcome: str = "all", q: str = "") -> dict:
    """Recent smart-router decisions from routing_log."""
    limit = max(10, min(150, int(limit or 50)))
    where_parts = ["1=1"]
    params: list = []

    if outcome == "failover":
        where_parts.append("outcome = 'failover'")
    elif outcome == "direct":
        where_parts.append("outcome != 'failover'")

    if q and q.strip():
        like = f"%{q.strip().lower()}%"
        where_parts.append("(LOWER(requested) LIKE ? OR LOWER(resolved) LIKE ? OR LOWER(reason) LIKE ?)")
        params.extend([like, like, like])

    where_sql = " AND ".join(where_parts)
    with db_connection() as conn:
        rows = conn.execute(
            f"""SELECT id,
                       datetime(ts, 'unixepoch', 'localtime'),
                       requested,
                       resolved,
                       reason,
                       COALESCE(est_tokens, 0),
                       COALESCE(has_tools, 0),
                       COALESCE(decision_ms, 0),
                       COALESCE(outcome, 'direct')
                FROM routing_log
                WHERE {where_sql}
                ORDER BY id DESC
                LIMIT ?""",
            tuple(params + [limit]),
        ).fetchall()

    return {
        "items": [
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
            }
            for r in rows
        ]
    }
