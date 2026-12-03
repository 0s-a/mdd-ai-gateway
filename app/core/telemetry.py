"""
Standalone Telemetry, Quotas, Usage Analytics & Playground Services.
Reads and writes exclusively to mdd_gateway.db (zero dependency on New-API).
"""

import time
from datetime import datetime as _dt
import httpx

from app.core import key_rotator, metadata_loader, quotas, smart_router, telemetry_writer, upstream_client
from app.core.database import get_connection, init_db
from app.core.models_catalog import MODEL_SPECS


def get_recent_errors(limit: int = 15) -> list[dict]:
    """Reads recent upstream errors from error_logs table in mdd_gateway.db."""
    errors = []
    try:
        conn = get_connection()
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
        conn.close()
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


async def get_live_metrics(client: httpx.AsyncClient) -> dict:
    """Builds complete live telemetry payload from mdd_gateway.db."""
    init_db()
    t0 = time.monotonic()
    report = quotas.build_quota_report()
    recent_errs = get_recent_errors(15)

    telemetry: dict = {
        "req_count_today": 0,
        "prompt_tokens_today": 0,
        "completion_tokens_today": 0,
        "total_tokens_today": 0,
        "avg_latency_sec": 0.0,
        "saved_usd_today": 0.0,
        "success_rate": 100.0,
        "active_channels": 0,
        "total_channels": 0,
        "groq_tpm_used": 0,
        "groq_tpm_limit": 8000,
        "groq_tpm_remaining": 8000,
        "hourly_chart": [],
        "models_distribution": [],
        "recent_logs": [],
        "recent_errors": recent_errs,
        "available_models": {},
        "models_catalog": [],
    }

    try:
        conn = get_connection()
        cur = conn.cursor()

        cur.execute("SELECT COUNT(*), SUM(CASE WHEN status=1 THEN 1 ELSE 0 END) FROM channels")
        tot_ch, act_ch = cur.fetchone()
        telemetry["total_channels"] = tot_ch or 0
        telemetry["active_channels"] = act_ch or 0

        # Active models per provider
        cur.execute("SELECT type, models FROM channels WHERE status=1")
        avail_map: dict[str, list[str]] = {}
        all_active_models: list[tuple[str, str]] = []
        type_names = {24: "Google Gemini", 1: "Groq Cloud", 20: "OpenRouter"}
        for ctype, models_str in cur.fetchall():
            pname = type_names.get(ctype, f"Provider #{ctype}")
            avail_map.setdefault(pname, [])
            for m in (models_str or "").split(","):
                m = m.strip()
                if not m:
                    continue
                if (m, pname) not in all_active_models:
                    all_active_models.append((m, pname))
                if m not in avail_map[pname] and "whisper" not in m and "orpheus" not in m:
                    avail_map[pname].append(m)
        telemetry["available_models"] = {"MDD Smart Router": ["mdd-auto"], **avail_map}

        # Today model usage
        cur.execute("""
            SELECT model_name, COUNT(*), COALESCE(SUM(prompt_tokens + completion_tokens), 0)
            FROM logs
            WHERE created_at >= strftime('%s', 'now', 'localtime', 'start of day', 'utc')
            GROUP BY model_name
        """)
        today_model_usage = {r[0]: {"reqs": r[1], "tokens": r[2]} for r in cur.fetchall()}

        # Catalog
        catalog_seen = set()
        catalog = []
        for m_id, pname in all_active_models:
            if m_id in catalog_seen:
                continue
            catalog_seen.add(m_id)
            spec = MODEL_SPECS.get(m_id, {})
            meta = metadata_loader.get_model_metadata(m_id) or {}
            usage = today_model_usage.get(m_id, {"reqs": 0, "tokens": 0})
            catalog.append({
                "id": m_id,
                "rank": spec.get("rank", 99),
                "gateway_priority": spec.get("gateway_priority", 99),
                "tier": spec.get("tier", "B"),
                "iq_score": spec.get("iq_score", 70),
                "provider": spec.get("provider", pname),
                "context": spec.get("context", str(meta.get("context_window") or "-")),
                "output": spec.get("output", str(meta.get("max_output") or "-")),
                "speed_tps": spec.get("speed_tps", 0),
                "speed": spec.get("speed", "-"),
                "live_ttft_ms": smart_router.get_model_ttft(m_id),
                "daily_limit": spec.get("daily_limit", 0),
                "minute_limit": spec.get("minute_limit", "-"),
                "limits": spec.get("limits", "-"),
                "skills": spec.get("skills", ["General"]),
                "description": spec.get("description", ""),
                "capabilities": meta.get("capabilities", {}),
                "pricing_per_1m": meta.get("pricing_per_1m", {"input": 0.0, "output": 0.0}),
                "reqs_today": usage["reqs"],
                "tokens_today": usage["tokens"],
            })
        catalog.sort(key=lambda x: x["rank"])
        telemetry["models_catalog"] = catalog

        # Today totals
        cur.execute("""
            SELECT COUNT(*), COALESCE(SUM(prompt_tokens), 0), COALESCE(SUM(completion_tokens), 0), COALESCE(AVG(use_time), 0)
            FROM logs
            WHERE created_at >= strftime('%s', 'now', 'localtime', 'start of day', 'utc')
        """)
        row = cur.fetchone()
        if row:
            telemetry["req_count_today"] = row[0]
            telemetry["prompt_tokens_today"] = row[1]
            telemetry["completion_tokens_today"] = row[2]
            telemetry["total_tokens_today"] = row[1] + row[2]
            telemetry["avg_latency_sec"] = round(row[3], 2)

        # Hourly chart
        cur.execute("""
            SELECT strftime('%H:00', created_at, 'unixepoch', 'localtime') as hr,
                   COUNT(*),
                   COALESCE(SUM(prompt_tokens + completion_tokens), 0)
            FROM logs
            WHERE created_at >= strftime('%s', 'now', 'localtime', 'start of day', 'utc')
            GROUP BY hr
            ORDER BY hr ASC
        """)
        for h in cur.fetchall():
            telemetry["hourly_chart"].append({"hour": h[0], "requests": h[1], "tokens": h[2]})

        # Models distribution
        cur.execute("""
            SELECT model_name, COUNT(*) as cnt, COALESCE(SUM(prompt_tokens + completion_tokens), 0)
            FROM logs
            WHERE created_at >= strftime('%s', 'now', 'localtime', 'start of day', 'utc')
            GROUP BY model_name
            ORDER BY cnt DESC
            LIMIT 6
        """)
        for m in cur.fetchall():
            telemetry["models_distribution"].append({
                "model": m[0] or "--",
                "count": m[1],
                "tokens": m[2],
            })

        # Per-minute RPM & Groq TPM
        cur.execute("""
            SELECT channel_id, COUNT(*)
            FROM logs
            WHERE created_at >= (strftime('%s', 'now') - 60)
            GROUP BY channel_id
        """)
        minute_usage_map = {r[0]: r[1] for r in cur.fetchall()}

        cur.execute("""
            SELECT COALESCE(SUM(prompt_tokens + completion_tokens), 0)
            FROM logs
            WHERE channel_id IN (SELECT id FROM channels WHERE type=1)
            AND created_at >= (strftime('%s', 'now') - 60)
        """)
        groq_tpm_used = cur.fetchone()[0] or 0
        groq_tpm_limit = int(telemetry.get("groq_tpm_limit") or 8000)
        telemetry["groq_tpm_limit"] = groq_tpm_limit
        telemetry["groq_tpm_used"] = groq_tpm_used
        telemetry["groq_tpm_remaining"] = max(0, groq_tpm_limit - groq_tpm_used)

        for _, prov in report.get("providers", {}).items():
            p_used_min = 0
            p_rem_min = 0
            for ch in prov.get("channels", []):
                ch_used_min = minute_usage_map.get(ch["id"], 0)
                ch["used_minute"] = ch_used_min
                ch["remaining_minute"] = max(0, ch.get("limit_rpm", 15) - ch_used_min)
                if ch.get("status") == "Active":
                    p_used_min += ch_used_min
                    p_rem_min += ch["remaining_minute"]
            prov["used_minute"] = p_used_min
            prov["remaining_minute"] = p_rem_min

        # Recent logs
        cur.execute("""
            SELECT datetime(l.created_at, 'unixepoch', 'localtime'),
                   l.model_name,
                   COALESCE(NULLIF(l.channel_name, ''), c.name, '--'),
                   COALESCE(l.token_name, ''),
                   l.prompt_tokens,
                   l.completion_tokens,
                   l.use_time,
                   l.is_stream
            FROM logs l
            LEFT JOIN channels c ON l.channel_id = c.id
            ORDER BY l.id DESC
            LIMIT 30
        """)
        for l in cur.fetchall():
            telemetry["recent_logs"].append({
                "time": l[0],
                "model": l[1] or "--",
                "channel": l[2] or "--",
                "token_name": l[3] or "--",
                "prompt_tokens": l[4],
                "completion_tokens": l[5],
                "total_tokens": l[4] + l[5],
                "latency_sec": round(l[6], 2),
                "is_stream": bool(l[7]),
            })

        # Saved USD today (per-model official pricing)
        cur.execute("""
            SELECT model_name, COALESCE(SUM(prompt_tokens), 0), COALESCE(SUM(completion_tokens), 0)
            FROM logs
            WHERE created_at >= strftime('%s', 'now', 'localtime', 'start of day', 'utc')
            GROUP BY model_name
        """)
        saved_today = sum(_calc_model_cost(r[0], r[1], r[2]) for r in cur.fetchall())
        telemetry["saved_usd_today"] = round(saved_today, 4)

        errors_today = cur.execute("""
            SELECT COUNT(*) FROM error_logs
            WHERE created_at >= strftime('%s', 'now', 'localtime', 'start of day', 'utc')
        """).fetchone()[0] or 0
        telemetry["errors_today"] = errors_today

        conn.close()
    except Exception as exc:
        telemetry["db_error"] = str(exc)

    total_reqs = telemetry["req_count_today"]
    errors_today = telemetry.get("errors_today", 0)
    telemetry["success_rate"] = 100.0 if (total_reqs + errors_today) == 0 else round((total_reqs / (total_reqs + errors_today)) * 100, 1)

    preferred_order = ["Google Gemini", "Groq Cloud", "OpenRouter"]
    ordered_providers = {}
    for pname in preferred_order:
        if pname in report.get("providers", {}):
            ordered_providers[pname] = report["providers"][pname]
    for pname, pval in report.get("providers", {}).items():
        if pname not in ordered_providers:
            ordered_providers[pname] = pval
    report["providers"] = ordered_providers

    report["backend"] = {
        "status": "online" if telemetry["active_channels"] > 0 else "degraded",
        "mode": "direct",
        "latency_ms": round((time.monotonic() - t0) * 1000, 1),
    }
    report["telemetry"] = telemetry
    report["smart_router"] = smart_router.get_routing_stats()
    return report


async def test_model_chat(client: httpx.AsyncClient, model: str, user_message: str) -> dict:
    """Direct Playground test using key_rotator & upstream_client."""
    start_time = time.monotonic()
    messages = [{"role": "user", "content": user_message}]
    resolved_model = model
    row_id = 0

    if model == "mdd-auto":
        resolved_model, _, row_id = await smart_router.pick_model(
            messages=messages, has_tools=False, http_client=client
        )

    channels = key_rotator.get_channels_for_model(resolved_model)
    if not channels:
        if row_id:
            smart_router.update_routing_outcome(row_id, "error")
        return {"success": False, "latency_ms": 0, "error": f"No active channels for {resolved_model}"}

    ch = channels[0]
    payload = {
        "model": resolved_model,
        "messages": messages,
        "max_tokens": 200,
        "temperature": 0.3,
    }
    try:
        body, status = await upstream_client.send_non_stream_direct(client, ch, payload, timeout=20.0)
        elapsed_sec = time.monotonic() - start_time
        elapsed_ms = round(elapsed_sec * 1000, 1)
        if status != 200:
            key_rotator.mark_key_failure(ch["id"], status)
            telemetry_writer.record_error_log(ch, resolved_model, status, body.decode("utf-8", errors="ignore"))
            if row_id:
                smart_router.update_routing_outcome(row_id, "error")
            return {
                "success": False,
                "status_code": status,
                "latency_ms": elapsed_ms,
                "error": body.decode("utf-8", errors="ignore"),
            }
        key_rotator.mark_key_success(ch["id"])
        smart_router.record_success(resolved_model, elapsed_ms)
        if row_id:
            smart_router.update_routing_outcome(row_id, "success")
        res_json = __import__("json").loads(body)
        choice = res_json.get("choices", [{}])[0].get("message", {})
        usage = res_json.get("usage", {})
        p_toks = usage.get("prompt_tokens", 0)
        c_toks = usage.get("completion_tokens", 0)
        telemetry_writer.record_request_log(resolved_model, ch, p_toks, c_toks, elapsed_sec, False)
        return {
            "success": True,
            "latency_ms": elapsed_ms,
            "model": res_json.get("model", resolved_model),
            "reply": choice.get("content", "(No content)"),
            "prompt_tokens": p_toks,
            "completion_tokens": c_toks,
            "total_tokens": usage.get("total_tokens", p_toks + c_toks),
        }
    except Exception as exc:
        if row_id:
            smart_router.update_routing_outcome(row_id, "error")
        return {"success": False, "latency_ms": round((time.monotonic() - start_time) * 1000, 1), "error": str(exc)}


def _calc_model_cost(model_id: str, prompt_toks: int, comp_toks: int) -> float:
    meta = metadata_loader.get_model_metadata(model_id)
    if not meta:
        return 0.0
    p = meta.get("pricing_per_1m", {})
    in_price = float(p.get("input", 0.0) or 0.0)
    out_price = float(p.get("output", 0.0) or 0.0)
    return ((prompt_toks / 1_000_000.0) * in_price) + ((comp_toks / 1_000_000.0) * out_price)


def _channel_type_to_provider(ch_type: int | None, model_id: str = "") -> str:
    if ch_type == 24:
        return "Google Gemini"
    if ch_type == 1:
        return "Groq Cloud"
    if ch_type == 20:
        return "OpenRouter"
    spec = MODEL_SPECS.get(model_id)
    return spec.get("provider", "--") if spec else "--"


def get_usage_analytics(days: int = 7, date_str: str | None = None) -> dict:
    days = max(1, min(90, int(days or 7)))
    selected_date = None
    start_ts = None
    end_ts = None

    if date_str:
        try:
            dt_obj = _dt.strptime(date_str.strip(), "%Y-%m-%d")
            start_ts = int(dt_obj.timestamp())
            end_ts = start_ts + 86400
            selected_date = dt_obj.strftime("%Y-%m-%d")
        except ValueError:
            selected_date = None

    result: dict = {
        "days": 1 if selected_date else days,
        "selected_date": selected_date,
        "summary": {
            "total_requests": 0,
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
            "avg_latency_sec": 0.0,
            "saved_usd": 0.0,
        },
        "timeline": [],
        "by_provider": [],
        "by_model": [],
        "by_channel": [],
        "smart_router_summary": {"total_decisions": 0, "failovers": 0, "avg_decision_ms": 0.0, "top_routed": []},
    }

    try:
        conn = get_connection()
        cur = conn.cursor()
        if selected_date and start_ts is not None and end_ts is not None:
            where_clause = f"l.created_at >= {start_ts} AND l.created_at < {end_ts}"
        elif days == 1:
            where_clause = "l.created_at >= strftime('%s', 'now', 'localtime', 'start of day', 'utc')"
        else:
            where_clause = f"l.created_at >= (strftime('%s', 'now') - {days * 86400})"

        cur.execute(f"""
            SELECT l.model_name, c.type, COUNT(*) as reqs,
                   COALESCE(SUM(l.prompt_tokens), 0), COALESCE(SUM(l.completion_tokens), 0), COALESCE(AVG(l.use_time), 0)
            FROM logs l
            LEFT JOIN channels c ON l.channel_id = c.id
            WHERE {where_clause}
            GROUP BY l.model_name, c.type
            ORDER BY reqs DESC
        """)

        model_agg: dict[str, dict] = {}
        prov_agg: dict[str, dict] = {}
        total_reqs = total_p = total_c = 0
        weighted_lat = total_saved = 0.0

        for m_name, ch_type, reqs, p_toks, c_toks, avg_lat in cur.fetchall():
            m_id = m_name or "--"
            prov = _channel_type_to_provider(ch_type, m_id)
            cost = _calc_model_cost(m_id, p_toks, c_toks)
            total_reqs += reqs
            total_p += p_toks
            total_c += c_toks
            weighted_lat += (avg_lat or 0.0) * reqs
            total_saved += cost

            ma = model_agg.setdefault(m_id, {
                "model": m_id, "provider": prov, "requests": 0, "prompt_tokens": 0,
                "completion_tokens": 0, "total_tokens": 0, "avg_latency_sec": 0.0, "_lat_sum": 0.0, "saved_usd": 0.0,
            })
            ma["requests"] += reqs
            ma["prompt_tokens"] += p_toks
            ma["completion_tokens"] += c_toks
            ma["total_tokens"] += p_toks + c_toks
            ma["_lat_sum"] += (avg_lat or 0.0) * reqs
            ma["saved_usd"] += cost

            pa = prov_agg.setdefault(prov, {
                "provider": prov, "requests": 0, "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "saved_usd": 0.0,
            })
            pa["requests"] += reqs
            pa["prompt_tokens"] += p_toks
            pa["completion_tokens"] += c_toks
            pa["total_tokens"] += p_toks + c_toks
            pa["saved_usd"] += cost

        for ma in model_agg.values():
            ma["avg_latency_sec"] = round(ma["_lat_sum"] / max(1, ma["requests"]), 2)
            ma["saved_usd"] = round(ma["saved_usd"], 4)
            del ma["_lat_sum"]
        for pa in prov_agg.values():
            pa["saved_usd"] = round(pa["saved_usd"], 4)

        result["by_model"] = sorted(model_agg.values(), key=lambda x: x["requests"], reverse=True)
        result["by_provider"] = sorted(prov_agg.values(), key=lambda x: x["requests"], reverse=True)
        result["summary"] = {
            "total_requests": total_reqs,
            "prompt_tokens": total_p,
            "completion_tokens": total_c,
            "total_tokens": total_p + total_c,
            "avg_tokens_per_req": round((total_p + total_c) / max(1, total_reqs)),
            "avg_latency_sec": round(weighted_lat / max(1, total_reqs), 2),
            "saved_usd": round(total_saved, 4),
            "errors_count": 0,
            "success_rate": 100.0,
            "peak_hour": None,
        }

        # Error count for the same timeframe
        err_where = where_clause.replace("l.created_at", "created_at")
        err_cnt = cur.execute(f"SELECT COUNT(*) FROM error_logs WHERE {err_where}").fetchone()[0] or 0
        result["summary"]["errors_count"] = err_cnt
        result["summary"]["success_rate"] = round((total_reqs / max(1, total_reqs + err_cnt)) * 100, 1)

        if selected_date:
            dt_sel = _dt.strptime(selected_date, "%Y-%m-%d")
            from datetime import timedelta as _td
            result["prev_date"] = (dt_sel - _td(days=1)).strftime("%Y-%m-%d")
            result["next_date"] = (dt_sel + _td(days=1)).strftime("%Y-%m-%d")

        # Usage breakdown by channel
        cur.execute(f"""
            SELECT COALESCE(NULLIF(l.channel_name, ''), c.name, '--') as ch_name,
                   c.type,
                   COUNT(*) as reqs,
                   COALESCE(SUM(l.prompt_tokens + l.completion_tokens), 0) as toks,
                   COALESCE(AVG(l.use_time), 0) as avg_lat
            FROM logs l
            LEFT JOIN channels c ON l.channel_id = c.id
            WHERE {where_clause}
            GROUP BY ch_name, c.type
            ORDER BY reqs DESC
        """)
        for ch_name, ctype, reqs, toks, avg_lat in cur.fetchall():
            result["by_channel"].append({
                "channel": ch_name,
                "provider": _channel_type_to_provider(ctype, ""),
                "requests": reqs,
                "total_tokens": toks,
                "avg_latency_sec": round(avg_lat or 0.0, 2),
            })

        is_hourly = bool(selected_date or days == 1)
        time_fmt = "%H:00" if is_hourly else "%m-%d"
        cur.execute(f"""
            SELECT strftime('{time_fmt}', l.created_at, 'unixepoch', 'localtime') as bucket,
                   strftime('%Y-%m-%d', l.created_at, 'unixepoch', 'localtime'),
                   COUNT(*), COALESCE(SUM(l.prompt_tokens + l.completion_tokens), 0)
            FROM logs l
            WHERE {where_clause}
            GROUP BY bucket
            ORDER BY MIN(l.created_at) ASC
        """)
        rows_tl = cur.fetchall()
        if is_hourly:
            hour_map = {b: (reqs, toks) for b, _fdate, reqs, toks in rows_tl}
            peak_pt = None
            for h in range(24):
                lbl = f"{h:02d}:00"
                reqs, toks = hour_map.get(lbl, (0, 0))
                pt = {"label": lbl, "date": None, "requests": reqs, "tokens": toks}
                result["timeline"].append(pt)
                if reqs > 0 and (peak_pt is None or reqs > peak_pt["requests"]):
                    peak_pt = {"hour": lbl, "requests": reqs, "tokens": toks}
            result["summary"]["peak_hour"] = peak_pt
        else:
            for b, fdate, reqs, toks in rows_tl:
                result["timeline"].append({"label": b, "date": fdate, "requests": reqs, "tokens": toks})

        # Smart router summary from same mdd_gateway.db
        if selected_date and start_ts is not None and end_ts is not None:
            r_where, r_params = "ts >= ? AND ts < ?", (start_ts, end_ts)
        else:
            r_where, r_params = "ts >= ?", (int(time.time()) - (days * 86400),)

        tot_d = cur.execute(f"SELECT COUNT(*) FROM routing_log WHERE {r_where}", r_params).fetchone()[0]
        fo_d = cur.execute(f"SELECT COUNT(*) FROM routing_log WHERE {r_where} AND outcome='failover'", r_params).fetchone()[0]
        avg_d = cur.execute(f"SELECT AVG(decision_ms) FROM routing_log WHERE {r_where}", r_params).fetchone()[0]
        top_r = cur.execute(f"SELECT resolved, COUNT(*) as cnt FROM routing_log WHERE {r_where} GROUP BY resolved ORDER BY cnt DESC LIMIT 6", r_params).fetchall()
        result["smart_router_summary"] = {
            "total_decisions": tot_d,
            "failovers": fo_d,
            "avg_decision_ms": round(avg_d or 0.0, 2),
            "top_routed": [{"model": r[0], "count": r[1]} for r in top_r],
        }
        conn.close()
    except Exception as exc:
        result["error"] = str(exc)

    return result


def get_model_detail(model_id: str) -> dict:
    meta = metadata_loader.get_model_metadata(model_id) or {}
    spec = MODEL_SPECS.get(model_id, {})
    health_obj = smart_router._health_registry.get(model_id)

    detail: dict = {
        "id": model_id,
        "display_name": meta.get("display_name") or model_id,
        "developer": meta.get("developer") or spec.get("provider", "--"),
        "provider": spec.get("provider") or meta.get("developer", "--"),
        "tier": spec.get("tier", "--"),
        "iq_score": spec.get("iq_score"),
        "rank": spec.get("rank"),
        "gateway_priority": spec.get("gateway_priority"),
        "description": spec.get("description", ""),
        "skills": spec.get("skills", []),
        "speed_tps": spec.get("speed_tps", 0),
        "speed": spec.get("speed", "--"),
        "daily_limit": spec.get("daily_limit", 0),
        "minute_limit": spec.get("minute_limit", "--"),
        "limits": spec.get("limits", "--"),
        "metadata": meta,
        "health": {
            "circuit_state": health_obj.state if health_obj else "CLOSED",
            "ttft_ms": health_obj.ttft_ema_ms if health_obj else None,
            "total_success": health_obj.total_success if health_obj else 0,
            "total_failures": health_obj.total_failures if health_obj else 0,
        },
        "usage": {"today_requests": 0, "today_tokens": 0, "week_requests": 0, "week_tokens": 0, "avg_latency_sec": 0.0, "saved_usd_7d": 0.0},
        "channels": [],
        "recent_logs": [],
    }

    try:
        conn = get_connection()
        cur = conn.cursor()

        cur.execute("SELECT id, name, type, status, models FROM channels ORDER BY id ASC")
        for ch_id, ch_name, ch_type, ch_status, ch_models in cur.fetchall():
            if model_id in {m.strip() for m in (ch_models or "").split(",") if m.strip()}:
                detail["channels"].append({
                    "id": ch_id,
                    "name": ch_name,
                    "provider": _channel_type_to_provider(ch_type, model_id),
                    "status": "Active" if ch_status == 1 else "Disabled",
                })

        r_today = cur.execute(
            "SELECT COUNT(*), COALESCE(SUM(prompt_tokens + completion_tokens), 0) FROM logs WHERE model_name=? AND created_at >= strftime('%s', 'now', 'localtime', 'start of day', 'utc')",
            (model_id,),
        ).fetchone()
        if r_today:
            detail["usage"]["today_requests"] = r_today[0]
            detail["usage"]["today_tokens"] = r_today[1]

        r_7d = cur.execute(
            "SELECT COUNT(*), COALESCE(SUM(prompt_tokens), 0), COALESCE(SUM(completion_tokens), 0), COALESCE(AVG(use_time), 0) FROM logs WHERE model_name=? AND created_at >= (strftime('%s', 'now') - 604800)",
            (model_id,),
        ).fetchone()
        if r_7d:
            detail["usage"]["week_requests"] = r_7d[0]
            detail["usage"]["week_tokens"] = r_7d[1] + r_7d[2]
            detail["usage"]["avg_latency_sec"] = round(r_7d[3], 2)
            detail["usage"]["saved_usd_7d"] = round(_calc_model_cost(model_id, r_7d[1], r_7d[2]), 4)

        rows = cur.execute("""
            SELECT datetime(l.created_at, 'unixepoch', 'localtime'),
                   COALESCE(NULLIF(l.channel_name, ''), c.name, '--'),
                   l.prompt_tokens, l.completion_tokens, l.use_time, l.is_stream
            FROM logs l
            LEFT JOIN channels c ON l.channel_id = c.id
            WHERE l.model_name = ?
            ORDER BY l.id DESC LIMIT 15
        """, (model_id,)).fetchall()
        for r in rows:
            detail["recent_logs"].append({
                "time": r[0], "channel": r[1], "prompt_tokens": r[2],
                "completion_tokens": r[3], "latency_sec": round(r[4], 2), "is_stream": bool(r[5]),
            })
        conn.close()
    except Exception as exc:
        detail["db_error"] = str(exc)

    return detail


async def get_provider_detail(client: httpx.AsyncClient, provider_name: str) -> dict:
    live = await get_live_metrics(client)
    prov_data = live.get("providers", {}).get(provider_name)
    models_list = [
        m for m in live.get("telemetry", {}).get("models_catalog", [])
        if m.get("provider") == provider_name
    ]
    channel_names = {c.get("name") for c in (prov_data or {}).get("channels", [])}
    prov_errors = [
        e for e in live.get("telemetry", {}).get("recent_errors", [])
        if e.get("channel") in channel_names
    ]
    return {
        "name": provider_name,
        "found": prov_data is not None,
        "provider": prov_data or {},
        "models": models_list,
        "recent_errors": prov_errors,
        "groq_tpm": {
            "used": live.get("telemetry", {}).get("groq_tpm_used", 0),
            "remaining": live.get("telemetry", {}).get("groq_tpm_remaining", 0),
            "limit": live.get("telemetry", {}).get("groq_tpm_limit", 8000),
        } if "Groq" in provider_name else None,
    }


def get_logs_paginated(
    page: int = 1,
    limit: int = 30,
    provider: str = "all",
    mode: str = "all",
    date_str: str | None = None,
    q: str = "",
) -> dict:
    """Paginated & filtered request logs from mdd_gateway.db."""
    page = max(1, int(page or 1))
    limit = max(10, min(100, int(limit or 30)))
    offset = (page - 1) * limit

    where_parts = ["1=1"]
    params: list = []

    if provider == "gemini":
        where_parts.append("(LOWER(l.model_name) LIKE '%gemini%' OR LOWER(l.model_name) LIKE '%gemma%')")
    elif provider == "groq":
        where_parts.append("(LOWER(l.model_name) LIKE '%qwen%' OR LOWER(l.model_name) LIKE '%allam%' OR LOWER(l.model_name) LIKE '%oss%' OR LOWER(l.model_name) LIKE '%whisper%')")
    elif provider == "openrouter":
        where_parts.append("(LOWER(l.model_name) LIKE '%nvidia%' OR l.model_name LIKE '%:free%' OR LOWER(l.model_name) LIKE '%liquid%')")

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
        where_parts.append("(LOWER(l.model_name) LIKE ? OR LOWER(COALESCE(l.channel_name, c.name, '')) LIKE ? OR LOWER(COALESCE(l.token_name, '')) LIKE ?)")
        params.extend([like, like, like])

    where_sql = " AND ".join(where_parts)

    conn = get_connection()
    cur = conn.cursor()

    total_count, total_toks, avg_lat = cur.execute(
        f"""SELECT COUNT(*), COALESCE(SUM(l.prompt_tokens + l.completion_tokens), 0), COALESCE(AVG(l.use_time), 0)
            FROM logs l
            LEFT JOIN channels c ON l.channel_id = c.id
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
            WHERE {where_sql}
            ORDER BY l.id DESC
            LIMIT ? OFFSET ?""",
        tuple(params + [limit, offset]),
    ).fetchall()
    conn.close()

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

    conn = get_connection()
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
    conn.close()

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
    conn = get_connection()
    cur = conn.cursor()
    rows = cur.execute(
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
    conn.close()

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


def get_live_monitor() -> dict:
    """Real-time channel topology, active models, active users/tokens, and event feed."""
    now_ts = int(time.time())
    key_snap = key_rotator.get_key_health_snapshot()
    conn = get_connection()
    cur = conn.cursor()

    channels_rows = cur.execute(
        """SELECT id, name, type, status, rpm_limit, rpd_limit, priority, models
           FROM channels ORDER BY type ASC, priority ASC, id ASC"""
    ).fetchall()

    # Last request per channel
    last_req_rows = cur.execute(
        """SELECT l.channel_id, l.model_name, COALESCE(NULLIF(l.token_name, ''), 'sk-madad'),
                  l.use_time, l.prompt_tokens + l.completion_tokens, l.is_stream, l.created_at
           FROM logs l
           INNER JOIN (
               SELECT channel_id, MAX(id) AS max_id FROM logs WHERE channel_id IS NOT NULL GROUP BY channel_id
           ) latest ON l.id = latest.max_id"""
    ).fetchall()
    last_req_map = {
        r[0]: {
            "model": r[1] or "--",
            "user": r[2] or "sk-madad",
            "latency_sec": round(r[3] or 0.0, 2),
            "tokens": r[4] or 0,
            "is_stream": bool(r[5]),
            "ts": r[6] or 0,
        }
        for r in last_req_rows
    }

    # RPM (last 60s)
    rpm_map = dict(cur.execute(
        "SELECT channel_id, COUNT(*) FROM logs WHERE created_at >= ? GROUP BY channel_id",
        (now_ts - 60,),
    ).fetchall())

    # RPD & tokens today (localtime start of day)
    today_rows = cur.execute(
        """SELECT channel_id, COUNT(*), COALESCE(SUM(prompt_tokens + completion_tokens), 0)
           FROM logs
           WHERE created_at >= strftime('%s', 'now', 'localtime', 'start of day', 'utc')
           GROUP BY channel_id"""
    ).fetchall()
    today_map = {r[0]: (r[1], r[2]) for r in today_rows}

    # Errors in last 1h per channel
    err_1h_map = dict(cur.execute(
        "SELECT channel_id, COUNT(*) FROM error_logs WHERE created_at >= ? GROUP BY channel_id",
        (now_ts - 3600,),
    ).fetchall())

    # Recent live feed (last 12 requests + errors combined)
    req_feed = cur.execute(
        """SELECT l.created_at, datetime(l.created_at, 'unixepoch', 'localtime'),
                  COALESCE(NULLIF(l.channel_name, ''), c.name, '--'),
                  l.model_name, COALESCE(NULLIF(l.token_name, ''), 'sk-madad'),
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

    # Active users/keys summary today
    users_rows = cur.execute(
        """SELECT COALESCE(NULLIF(token_name, ''), 'sk-madad') AS uname,
                  COUNT(*) AS reqs,
                  COALESCE(SUM(prompt_tokens + completion_tokens), 0) AS toks,
                  MAX(created_at) AS last_ts
           FROM logs
           WHERE created_at >= strftime('%s', 'now', 'localtime', 'start of day', 'utc')
           GROUP BY uname
           ORDER BY reqs DESC LIMIT 8"""
    ).fetchall()
    conn.close()

    nodes = []
    counts = {"total": 0, "active": 0, "standby": 0, "isolated": 0, "disabled": 0}
    providers_summary: dict[str, dict] = {}

    for cid, name, ctype, status, rpm_lim, rpd_lim, prio, models_str in channels_rows:
        prov = _channel_type_to_provider(ctype, "")
        kh = key_snap.get(cid, {})
        last_req = last_req_map.get(cid)
        age_sec = (now_ts - last_req["ts"]) if (last_req and last_req["ts"]) else None
        rpm_used = rpm_map.get(cid, 0)
        rpd_used, toks_today = today_map.get(cid, (0, 0))
        errs_1h = err_1h_map.get(cid, 0)

        if status != 1:
            state = "disabled"
        elif kh and not kh.get("healthy", True):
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

        models_list = [m.strip() for m in (models_str or "").split(",") if m.strip()]
        nodes.append({
            "id": cid,
            "name": name,
            "provider": prov,
            "type": ctype,
            "state": state,
            "status_enabled": status == 1,
            "priority": prio,
            "rpm_used": rpm_used,
            "rpm_limit": rpm_lim or 15,
            "rpd_used": rpd_used,
            "rpd_limit": rpd_lim or 1500,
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
