"""
Real-Time Channel Topology & Live Monitor Service
grounded in QuotaTracker, provider-timezone Quotas report, and mdd_gateway.db.
"""

import time

from app.core import analytics, key_rotator, providers, quota_tracker, quotas
from app.core.database import db_connection


def get_live_monitor() -> dict:
    """Real-time channel topology, active models, active users/tokens, and event feed."""
    now_ts = int(time.time())
    quota_report = quotas.build_quota_report()
    matrix = quota_tracker.get_quota_matrix()
    key_snap = key_rotator.get_key_health_snapshot()

    report_by_cid = {
        ch["id"]: ch
        for prov in quota_report.get("providers", {}).values()
        for ch in prov.get("channels", [])
    }
    matrix_by_cid = {ch["id"]: ch for ch in matrix.get("channels", [])}

    g_start_ts, _, _ = providers.get_provider_reset_window(24)
    u_start_ts, _, _ = providers.get_provider_reset_window(1)

    with db_connection() as conn:
        cur = conn.cursor()
        channels_rows = cur.execute(
            """SELECT id, name, type, status, priority
               FROM channels ORDER BY type ASC, priority ASC, id ASC"""
        ).fetchall()

        cml_rows = cur.execute(
            """SELECT channel_id, model_id, rpm_limit, rpd_limit
               FROM channel_model_limits
               WHERE entitlement = 'verified'"""
        ).fetchall()
        ch_cml_map: dict[int, list[tuple]] = {}
        for cid_l, mid_l, rpm_l, rpd_l in cml_rows:
            ch_cml_map.setdefault(cid_l, []).append((mid_l, rpm_l, rpd_l))

        last_req_rows = cur.execute(
            """SELECT l.channel_id, l.model_name, COALESCE(NULLIF(l.token_name, ''), 'anonymous'),
                      l.use_time, l.prompt_tokens + l.completion_tokens, l.is_stream, l.created_at
               FROM logs l
               INNER JOIN (
                   SELECT channel_id, MAX(id) AS max_id FROM logs WHERE channel_id IS NOT NULL GROUP BY channel_id
               ) latest ON l.id = latest.max_id"""
        ).fetchall()
        last_req_map = {
            r[0]: {
                "model": r[1] or "--",
                "user": r[2] or "anonymous",
                "latency_sec": round(r[3] or 0.0, 2),
                "tokens": r[4] or 0,
                "is_stream": bool(r[5]),
                "ts": r[6] or 0,
            }
            for r in last_req_rows
        }

        rpm_map = dict(cur.execute(
            "SELECT channel_id, COUNT(*) FROM logs WHERE created_at >= ? GROUP BY channel_id",
            (now_ts - 60,),
        ).fetchall())

        g_tok_map = dict(cur.execute(
            """SELECT channel_id, COALESCE(SUM(prompt_tokens + completion_tokens), 0)
               FROM logs WHERE created_at >= ? GROUP BY channel_id""",
            (g_start_ts,),
        ).fetchall())
        u_tok_map = dict(cur.execute(
            """SELECT channel_id, COALESCE(SUM(prompt_tokens + completion_tokens), 0)
               FROM logs WHERE created_at >= ? GROUP BY channel_id""",
            (u_start_ts,),
        ).fetchall())

        err_1h_map = dict(cur.execute(
            "SELECT channel_id, COUNT(*) FROM error_logs WHERE created_at >= ? GROUP BY channel_id",
            (now_ts - 3600,),
        ).fetchall())

        req_feed = cur.execute(
            """SELECT l.created_at, datetime(l.created_at, 'unixepoch', 'localtime'),
                      COALESCE(NULLIF(l.channel_name, ''), c.name, '--'),
                      l.model_name, COALESCE(NULLIF(l.token_name, ''), 'anonymous'),
                      l.use_time, l.prompt_tokens + l.completion_tokens, l.is_stream
               FROM logs l LEFT JOIN channels c ON l.channel_id = c.id
               ORDER BY l.id DESC LIMIT 10"""
        ).fetchall()
        err_feed = cur.execute(
            """SELECT created_at, datetime(created_at, 'unixepoch', 'localtime'),
                      COALESCE(NULLIF(channel_name, ''), '--'),
                      COALESCE(NULLIF(model_name, ''), '--'),
                      status_code, message
               FROM error_logs ORDER BY id DESC LIMIT 6"""
        ).fetchall()

        users_rows = cur.execute(
            """SELECT COALESCE(NULLIF(token_name, ''), 'anonymous') AS uname,
                      COUNT(*) AS reqs,
                      COALESCE(SUM(prompt_tokens + completion_tokens), 0) AS toks,
                      MAX(created_at) AS last_ts
               FROM logs
               WHERE created_at >= strftime('%s', 'now', 'localtime', 'start of day', 'utc')
               GROUP BY uname
               ORDER BY reqs DESC LIMIT 8"""
        ).fetchall()

    nodes = []
    counts = {"total": 0, "active": 0, "standby": 0, "isolated": 0, "disabled": 0}
    providers_summary: dict[str, dict] = {}

    for cid, name, ctype, status, prio in channels_rows:
        prov = analytics._channel_type_to_provider(ctype, "")
        kh = key_snap.get(cid, {})
        r_ch = report_by_cid.get(cid) or {}
        m_ch = matrix_by_cid.get(cid) or {}
        last_req = last_req_map.get(cid)
        age_sec = (now_ts - last_req["ts"]) if (last_req and last_req["ts"]) else None

        matrix_models = m_ch.get("models", [])
        isolated_models = [m["model_id"] for m in matrix_models if m.get("state") != "OK"]
        verified_chat_models = [
            m for m in matrix_models
            if m.get("entitlement") == "verified" and m.get("endpoint_kind") == "chat"
        ]
        if m_ch.get("quota_scope") == "per_channel":
            mem_rpm = max((int(m.get("used_rpm_60s") or 0) for m in matrix_models), default=0)
        else:
            mem_rpm = sum(int(m.get("used_rpm_60s") or 0) for m in matrix_models)

        rpm_used = max(int(rpm_map.get(cid, 0) or 0), mem_rpm)
        toks_today = int((g_tok_map if ctype == 24 else u_tok_map).get(cid, 0) or 0)
        errs_1h = int(err_1h_map.get(cid, 0) or 0)

        entries = ch_cml_map.get(cid, [])
        models_list = [e[0] for e in entries if e[0] != "*"]
        rpm_lim = int(r_ch.get("limit_rpm") or 0)
        rpd_lim = int(r_ch.get("limit_rpd") or 0)
        rpd_used = int(r_ch.get("used_today") or 0)
        remaining_rpd = int(r_ch.get("remaining_rpd") or 0)
        blocked_models_count = int(r_ch.get("blocked_models") or len(isolated_models))

        pool_runtime_state = r_ch.get("runtime_state", "OK")
        all_verified_isolated = bool(
            verified_chat_models
            and all(m.get("state") != "OK" for m in verified_chat_models)
        )
        is_isolated = (
            pool_runtime_state != "OK"
            or all_verified_isolated
            or (bool(kh) and not kh.get("healthy", True))
        )

        if status != 1:
            state = "disabled"
        elif is_isolated:
            state = "isolated"
        elif age_sec is not None and age_sec <= 60:
            state = "active"
        else:
            state = "standby"

        counts["total"] += 1
        counts[state] += 1

        ps = providers_summary.setdefault(prov, {"provider": prov, "total": 0, "active": 0, "isolated": 0, "standby": 0, "disabled": 0})
        ps["total"] += 1
        ps[state] += 1

        nodes.append({
            "id": cid,
            "name": name,
            "provider": prov,
            "type": ctype,
            "state": state,
            "status_enabled": status == 1,
            "priority": prio,
            "rpm_used": rpm_used,
            "rpm_limit": rpm_lim,
            "rpd_used": rpd_used,
            "rpd_limit": rpd_lim,
            "remaining_rpd": remaining_rpd,
            "blocked_models_count": blocked_models_count,
            "isolated_models": isolated_models,
            "tokens_today": toks_today,
            "errors_1h": errs_1h,
            "cooldown_rem_sec": kh.get("cooldown_rem_sec", 0),
            "last_error_code": kh.get("last_code"),
            "current_model": last_req["model"] if last_req else "--",
            "current_user": last_req["user"] if last_req else "--",
            "last_latency_sec": last_req["latency_sec"] if last_req else 0.0,
            "last_tokens": last_req["tokens"] if last_req else 0,
            "last_is_stream": last_req["is_stream"] if last_req else False,
            "last_seen_ago_sec": age_sec,
            "models": models_list,
        })

    feed = []
    for ts, tstr, ch_n, mod, usr, lat, toks, strm in req_feed:
        feed.append({
            "ts": ts,
            "time": tstr,
            "kind": "ok",
            "channel": ch_n,
            "model": mod or "--",
            "user": usr,
            "latency_sec": round(lat or 0.0, 2),
            "tokens": toks or 0,
            "is_stream": bool(strm),
            "status_code": 200,
        })
    for ts, tstr, ch_n, mod, code, msg in err_feed:
        feed.append({
            "ts": ts,
            "time": tstr,
            "kind": "error",
            "channel": ch_n,
            "model": mod,
            "user": "--",
            "status_code": code,
            "message": (msg or "")[:120],
        })
    feed.sort(key=lambda x: x["ts"], reverse=True)

    return {
        "counts": counts,
        "providers": list(providers_summary.values()),
        "nodes": nodes,
        "active_users": [
            {"user": r[0], "requests": r[1], "tokens": r[2], "last_seen_ago_sec": max(0, now_ts - (r[3] or now_ts))}
            for r in users_rows
        ],
        "feed": feed[:12],
    }
