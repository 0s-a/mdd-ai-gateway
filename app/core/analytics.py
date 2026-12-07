"""
Live Metrics, Cost/Usage Analytics, and Catalog Detail Services
backed by mdd_gateway.db, SSOT Registry, Quotas, and QuotaTracker.
"""

from datetime import datetime as _dt, timedelta as _td
import time

import httpx

from app.core import logs_query, providers, quota_tracker, quotas, registry, smart_router
from app.core.database import db_connection, init_db


def _compute_model_tier(model_id: str, endpoint_kind: str, context_window: int, status: str = "active") -> str:
    ep = (endpoint_kind or "chat").lower()
    if ep.startswith("audio"):
        return "Audio"
    if ep == "chat" and (status or "active") == "active":
        mid_l = (model_id or "").lower()
        if int(context_window or 0) >= 1_000_000 or any(
            k in mid_l for k in ("550b", "120b", "397b", "gemini-4", "gemini-3.6", "gemini-3.5-flash", "gemini-3-flash")
        ):
            return "S"
        return "A"
    return "B"


def _build_skills_list(endpoint_kind: str, caps: dict) -> list[str]:
    skills = [endpoint_kind or "chat"]
    for flag, label in (("tools", "tools"), ("vision", "vision"), ("reasoning", "reasoning"), ("structured_outputs", "json")):
        if caps.get(flag):
            skills.append(label)
    return skills


def _calc_model_cost(model_id: str, prompt_toks: int, comp_toks: int) -> float:
    meta = registry.get_model(model_id)
    if not meta:
        return 0.0
    p = meta.get("pricing_per_1m", {})
    in_price = float(p.get("input", 0.0) or 0.0)
    out_price = float(p.get("output", 0.0) or 0.0)
    return ((prompt_toks / 1_000_000.0) * in_price) + ((comp_toks / 1_000_000.0) * out_price)


def _channel_type_to_provider(ch_type: int | None, model_id: str = "") -> str:
    if ch_type is not None:
        spec_p = providers.get_provider(ch_type)
        if spec_p:
            return spec_p.display_name
    meta = registry.get_model(model_id) if model_id else None
    if meta and meta.get("provider_type"):
        return providers.get_provider_name(meta["provider_type"])
    return "--"


async def get_live_metrics(client: httpx.AsyncClient) -> dict:
    """Builds complete live telemetry payload grounded in Foundation + QuotaTracker."""
    init_db()
    t0 = time.monotonic()
    report = quotas.build_quota_report()
    matrix = quota_tracker.get_quota_matrix()
    recent_errs = logs_query.get_recent_errors(15)
    now_cutoff_60s = int(time.time()) - 60

    telemetry: dict = {
        "req_count_today": 0,
        "prompt_tokens_today": 0,
        "completion_tokens_today": 0,
        "total_tokens_today": 0,
        "avg_latency_sec": 0.0,
        "p50_latency_sec": 0.0,
        "p95_latency_sec": 0.0,
        "saved_usd_today": 0.0,
        "success_rate": 100.0,
        "first_try_success_pct": 100.0,
        "terminal_errors_today": 0,
        "channel_retries_today": 0,
        "active_channels": 0,
        "total_channels": 0,
        "groq_tpm_used": 0,
        "groq_tpm_limit": 0,
        "groq_tpm_remaining": 0,
        "hourly_chart": [],
        "models_distribution": [],
        "recent_logs": [],
        "recent_errors": recent_errs,
        "available_models": {},
        "models_catalog": [],
    }

    matrix_by_cid = {ch["id"]: ch for ch in matrix.get("channels", [])}

    try:
        with db_connection() as conn:
            cur = conn.cursor()

            cur.execute("SELECT COUNT(*), SUM(CASE WHEN status=1 THEN 1 ELSE 0 END) FROM channels")
            tot_ch, act_ch = cur.fetchone()
            telemetry["total_channels"] = tot_ch or 0
            telemetry["active_channels"] = act_ch or 0

            # Active verified chat models per provider from Foundation schema
            cur.execute("""
                SELECT c.type, cml.model_id, mc.display_name, mc.owned_by, mc.endpoint_kind,
                       mc.context_window, mc.max_output_tokens, mc.supports_tools,
                       mc.supports_vision, mc.supports_reasoning, mc.supports_json,
                       mc.is_alias, mc.status, cml.entitlement,
                       MAX(cml.rpm_limit), MAX(cml.rpd_limit), MAX(cml.tpm_limit),
                       MAX(cml.itpm_limit), MAX(cml.otpm_limit), MAX(cml.max_output_cap),
                       mc.family, mc.modality, mc.provider_constraints
                FROM channel_model_limits cml
                JOIN channels c ON c.id = cml.channel_id
                LEFT JOIN models_catalog mc ON mc.model_id = cml.model_id
                WHERE c.status = 1 AND cml.model_id != '*' AND cml.entitlement = 'verified'
                GROUP BY c.type, cml.model_id
            """)
            avail_map: dict[str, list[str]] = {}
            all_active_models: list[tuple[str, str, dict]] = []
            for row_m in cur.fetchall():
                (
                    ctype, m_id, d_name, owned_by, ep_kind, ctx_w, max_out,
                    s_tools, s_vis, s_reas, s_json, is_alias, m_status, _ent,
                    m_rpm, m_rpd, m_tpm, m_itpm, m_otpm, m_out_cap,
                    m_family, m_modality, m_constraints,
                ) = row_m
                pname = providers.get_provider_name(ctype)
                avail_map.setdefault(pname, [])
                ep = ep_kind or "chat"
                row_meta = {
                    "display_name": d_name or m_id,
                    "owned_by": owned_by or pname,
                    "family": m_family or "--",
                    "modality": m_modality or "text -> text",
                    "provider_constraints": m_constraints or "",
                    "endpoint_kind": ep,
                    "context_window": ctx_w or 0,
                    "max_output_tokens": max_out or 0,
                    "capabilities": {
                        "tools": bool(s_tools),
                        "vision": bool(s_vis),
                        "reasoning": bool(s_reas),
                        "structured_outputs": bool(s_json),
                    },
                    "is_alias": bool(is_alias),
                    "status": m_status or "active",
                    "rpm_limit": m_rpm,
                    "rpd_limit": m_rpd,
                    "tpm_limit": m_tpm,
                    "itpm_limit": m_itpm,
                    "otpm_limit": m_otpm,
                    "max_output_cap": m_out_cap,
                }
                all_active_models.append((m_id, pname, row_meta))
                if ep == "chat" and not is_alias and m_id not in avail_map[pname]:
                    avail_map[pname].append(m_id)
            telemetry["available_models"] = {"MDD Smart Router": ["mdd-auto"], **avail_map}

            # Today model usage
            cur.execute("""
                SELECT model_name, COUNT(*), COALESCE(SUM(prompt_tokens + completion_tokens), 0)
                FROM logs
                WHERE created_at >= strftime('%s', 'now', 'localtime', 'start of day', 'utc')
                GROUP BY model_name
            """)
            today_model_usage = {r[0]: {"reqs": r[1], "tokens": r[2]} for r in cur.fetchall()}

            model_active_channels: dict[str, int] = {}
            model_blocked_channels: dict[str, int] = {}
            for ch_m in matrix.get("channels", []):
                if ch_m.get("status") != "Active":
                    continue
                for m_row in ch_m.get("models", []):
                    if m_row.get("entitlement") != "verified":
                        continue
                    mid_k = m_row.get("model_id")
                    if not mid_k:
                        continue
                    model_active_channels[mid_k] = model_active_channels.get(mid_k, 0) + 1
                    if m_row.get("state", "OK") != "OK":
                        model_blocked_channels[mid_k] = model_blocked_channels.get(mid_k, 0) + 1

            catalog_seen = set()
            catalog = []
            for idx_m, (m_id, pname, rmeta) in enumerate(all_active_models):
                if m_id in catalog_seen:
                    continue
                catalog_seen.add(m_id)
                ssot_meta = registry.get_model(m_id) or {}
                usage = today_model_usage.get(m_id, {"reqs": 0, "tokens": 0})
                ctx_val = rmeta["context_window"] or ssot_meta.get("context_window") or 0
                out_val = rmeta["max_output_cap"] or rmeta["max_output_tokens"] or ssot_meta.get("max_output_tokens") or 0
                health_obj = smart_router._health_registry.get(m_id)
                ttft_val = round(float(health_obj.ttft_ema_ms), 1) if (health_obj and health_obj.ttft_ema_ms is not None) else None
                lim_parts = []
                if rmeta.get("rpm_limit"):
                    lim_parts.append(f"{rmeta['rpm_limit']} RPM")
                if rmeta.get("rpd_limit"):
                    lim_parts.append(f"{rmeta['rpd_limit']} RPD")
                if rmeta.get("tpm_limit"):
                    lim_parts.append(f"{rmeta['tpm_limit']} TPM")
                if rmeta.get("itpm_limit"):
                    lim_parts.append(f"{rmeta['itpm_limit']} ITPM")
                if rmeta.get("otpm_limit"):
                    lim_parts.append(f"{rmeta['otpm_limit']} OTPM")
                catalog.append({
                    "id": m_id,
                    "rank": idx_m + 1,
                    "gateway_priority": idx_m + 1,
                    "tier": _compute_model_tier(m_id, rmeta["endpoint_kind"], ctx_val, rmeta["status"]),
                    "iq_score": 0,
                    "provider": pname,
                    "family": rmeta["family"] or ssot_meta.get("family", "--"),
                    "modality": rmeta["modality"] or ssot_meta.get("modality", "text -> text"),
                    "endpoint_kind": rmeta["endpoint_kind"],
                    "provider_constraints": rmeta["provider_constraints"] or ssot_meta.get("provider_constraints", ""),
                    "context": f"{ctx_val:,}" if ctx_val else "-",
                    "output": f"{out_val:,}" if out_val else "-",
                    "context_window": int(ctx_val or 0),
                    "max_output": int(out_val or 0),
                    "speed_tps": 0,
                    "speed": "-",
                    "live_ttft_ms": ttft_val,
                    "ttft_ms": ttft_val,
                    "circuit_state": health_obj.state if health_obj else "CLOSED",
                    "total_success": health_obj.total_success if health_obj else 0,
                    "total_failures": health_obj.total_failures if health_obj else 0,
                    "daily_limit": rmeta.get("rpd_limit") or 0,
                    "minute_limit": f"{rmeta['rpm_limit']} RPM" if rmeta.get("rpm_limit") else "-",
                    "rpm_limit": rmeta.get("rpm_limit"),
                    "rpd_limit": rmeta.get("rpd_limit"),
                    "tpm_limit": rmeta.get("tpm_limit"),
                    "itpm_limit": rmeta.get("itpm_limit"),
                    "otpm_limit": rmeta.get("otpm_limit"),
                    "active_channels": model_active_channels.get(m_id, 0),
                    "blocked_channels": model_blocked_channels.get(m_id, 0),
                    "limits": " | ".join(lim_parts) if lim_parts else "Shared / Unspecified",
                    "skills": _build_skills_list(rmeta["endpoint_kind"], rmeta["capabilities"]),
                    "description": rmeta["provider_constraints"] or rmeta["display_name"],
                    "capabilities": rmeta["capabilities"],
                    "pricing_per_1m": ssot_meta.get("pricing_per_1m", {"input": 0.0, "output": 0.0}),
                    "reqs_today": usage["reqs"],
                    "tokens_today": usage["tokens"],
                })
            catalog.sort(key=lambda c: (0 if c.get("endpoint_kind") == "chat" else 1, -(c.get("reqs_today") or 0), -(c.get("context_window") or 0), c.get("id") or ""))
            for pos, item in enumerate(catalog, 1):
                item["rank"] = pos
                item["gateway_priority"] = pos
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

            # Per-minute RPM & tokens from logs combined with QuotaTracker sliding windows
            minute_usage_map = dict(cur.execute(
                "SELECT channel_id, COUNT(*) FROM logs WHERE created_at >= ? GROUP BY channel_id",
                (now_cutoff_60s,),
            ).fetchall())
            minute_tok_map = dict(cur.execute(
                """SELECT channel_id, COALESCE(SUM(prompt_tokens + completion_tokens), 0)
                   FROM logs WHERE created_at >= ? GROUP BY channel_id""",
                (now_cutoff_60s,),
            ).fetchall())

            # Recent logs
            cur.execute("""
                SELECT datetime(l.created_at, 'unixepoch', 'localtime'),
                       l.model_name,
                       COALESCE(NULLIF(l.channel_name, ''), c.name, '--'),
                       COALESCE(l.token_name, ''),
                       l.prompt_tokens,
                       l.completion_tokens,
                       l.use_time,
                       l.is_stream,
                       COALESCE(l.request_id, ''),
                       COALESCE(l.cache_hit, 0),
                       COALESCE(l.usage_estimated, 0),
                       l.ttft_ms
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
                    "request_id": l[8],
                    "cache_hit": bool(l[9]),
                    "usage_estimated": bool(l[10]),
                    "ttft_ms": round(float(l[11]), 1) if l[11] is not None else None,
                })

            # Saved USD today
            cur.execute("""
                SELECT model_name, COALESCE(SUM(prompt_tokens), 0), COALESCE(SUM(completion_tokens), 0)
                FROM logs
                WHERE created_at >= strftime('%s', 'now', 'localtime', 'start of day', 'utc')
                GROUP BY model_name
            """)
            saved_today = sum(_calc_model_cost(r[0], r[1], r[2]) for r in cur.fetchall())
            telemetry["saved_usd_today"] = round(saved_today, 4)

            errors_today, term_errs_today, recov_errs_today = cur.execute("""
                SELECT COUNT(*),
                       COALESCE(SUM(CASE WHEN COALESCE(is_terminal, 0) = 1 THEN 1 ELSE 0 END), 0),
                       COALESCE(SUM(CASE WHEN COALESCE(is_terminal, 0) = 0 THEN 1 ELSE 0 END), 0)
                FROM error_logs
                WHERE created_at >= strftime('%s', 'now', 'localtime', 'start of day', 'utc')
            """).fetchone()
            telemetry["errors_today"] = errors_today or 0
            telemetry["terminal_errors_today"] = term_errs_today or 0
            telemetry["channel_retries_today"] = recov_errs_today or 0

            # Percentiles (p50 / p95) and first-try success ratio today
            lat_rows = cur.execute("""
                SELECT use_time FROM logs
                WHERE created_at >= strftime('%s', 'now', 'localtime', 'start of day', 'utc')
                  AND use_time > 0
                ORDER BY use_time ASC
            """).fetchall()
            if lat_rows:
                lats = [float(r[0]) for r in lat_rows]
                telemetry["p50_latency_sec"] = round(lats[len(lats) // 2], 2)
                p95_idx = min(len(lats) - 1, int(len(lats) * 0.95))
                telemetry["p95_latency_sec"] = round(lats[p95_idx], 2)

            rt_tot_today, rt_fo_today = cur.execute("""
                SELECT COUNT(*),
                       COALESCE(SUM(CASE WHEN failover_used = 1 THEN 1 ELSE 0 END), 0)
                FROM routing_log
                WHERE ts >= strftime('%s', 'now', 'localtime', 'start of day', 'utc')
                  AND outcome IN ('success', 'failover')
            """).fetchone()
            if rt_tot_today:
                direct_ok = max(0, (rt_tot_today or 0) - (rt_fo_today or 0))
                telemetry["first_try_success_pct"] = round((direct_ok / rt_tot_today) * 100, 1)

        # Accurate Groq TPM from active Groq channels in QuotaTracker matrix + 60s usage
        groq_tpm_limit = 0
        groq_tpm_used = 0
        for ch_m in matrix.get("channels", []):
            if ch_m.get("type") != 1 or ch_m.get("status") != "Active":
                continue
            verified_chat = [
                m for m in ch_m.get("models", [])
                if m.get("entitlement") == "verified" and m.get("endpoint_kind") == "chat"
            ]
            caps = [
                int(m.get("tpm_limit") or m.get("itpm_limit") or 0)
                for m in verified_chat
                if (m.get("tpm_limit") or m.get("itpm_limit"))
            ]
            ch_cap = max(caps) if caps else 8000
            mem_tok = sum(int(m.get("used_tpm_60s") or 0) for m in ch_m.get("models", []))
            db_tok = int(minute_tok_map.get(ch_m["id"], 0) or 0)
            groq_tpm_limit += ch_cap
            groq_tpm_used += max(mem_tok, db_tok)

        telemetry["groq_tpm_limit"] = groq_tpm_limit
        telemetry["groq_tpm_used"] = groq_tpm_used
        telemetry["groq_tpm_remaining"] = max(0, groq_tpm_limit - groq_tpm_used)

        for _, prov in report.get("providers", {}).items():
            p_used_min = 0
            p_rem_min = 0
            for ch in prov.get("channels", []):
                m_ch = matrix_by_cid.get(ch["id"]) or {}
                if m_ch.get("quota_scope") == "per_channel":
                    mem_rpm = max((int(m.get("used_rpm_60s") or 0) for m in m_ch.get("models", [])), default=0)
                else:
                    mem_rpm = sum(int(m.get("used_rpm_60s") or 0) for m in m_ch.get("models", []))
                ch_used_min = max(int(minute_usage_map.get(ch["id"], 0) or 0), mem_rpm)
                ch_lim_rpm = int(ch.get("limit_rpm") or 0)
                ch["used_minute"] = ch_used_min
                ch["remaining_minute"] = max(0, ch_lim_rpm - ch_used_min) if ch_lim_rpm > 0 else 0
                if ch.get("status") == "Active":
                    p_used_min += ch_used_min
                    p_rem_min += ch["remaining_minute"]
            prov["used_minute"] = p_used_min
            prov["remaining_minute"] = p_rem_min
    except Exception as exc:
        telemetry["db_error"] = str(exc)

    total_reqs = telemetry["req_count_today"]
    term_errors_today = telemetry.get("terminal_errors_today", 0)
    telemetry["success_rate"] = 100.0 if (total_reqs + term_errors_today) == 0 else round((total_reqs / (total_reqs + term_errors_today)) * 100, 1)

    preferred_order = ["Google Gemini", "Groq Cloud", "OpenRouter"]
    ordered_providers = {}
    for pname in preferred_order:
        if pname in report.get("providers", {}):
            ordered_providers[pname] = report["providers"][pname]
    for pname, pval in report.get("providers", {}).items():
        if pname not in ordered_providers:
            ordered_providers[pname] = pval
    report["providers"] = ordered_providers

    providers_meta = []
    for pname, pval in ordered_providers.items():
        chs = pval.get("channels") or []
        first_ch = chs[0] if chs else {}
        ctype = first_ch.get("type")
        spec = providers.get_provider(ctype) if ctype is not None else None
        providers_meta.append({
            "slug": spec.slug if spec else pname.lower().replace(" ", "_"),
            "display_name": pname,
            "type_id": ctype,
            "reset_timezone": first_ch.get("reset_timezone") or (spec.reset_timezone if spec else "UTC"),
            "reset_countdown": pval.get("reset_countdown", "--:--"),
            "quota_scope": first_ch.get("quota_scope") or (spec.quota_scope if spec else "per_model"),
            "channels_count": pval.get("channels_count", 0),
        })
    report["providers_meta"] = providers_meta
    report["window_meta"] = {
        "local_tz": time.tzname[time.daylight] if time.daylight else time.tzname[0],
        "quota_cycle": "provider_tz",
        "traffic_window": "local_day",
        "router_window": "rolling_24h",
    }

    report["backend"] = {
        "status": "online" if telemetry["active_channels"] > 0 else "degraded",
        "mode": "direct",
        "latency_ms": round((time.monotonic() - t0) * 1000, 1),
    }
    report["telemetry"] = telemetry
    report["smart_router"] = smart_router.get_routing_stats()
    return report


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
        with db_connection() as conn:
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

            err_where = where_clause.replace("l.created_at", "created_at")
            err_cnt = cur.execute(f"SELECT COUNT(*) FROM error_logs WHERE {err_where}").fetchone()[0] or 0
            result["summary"]["errors_count"] = err_cnt
            result["summary"]["success_rate"] = round((total_reqs / max(1, total_reqs + err_cnt)) * 100, 1)

            if selected_date:
                dt_sel = _dt.strptime(selected_date, "%Y-%m-%d")
                result["prev_date"] = (dt_sel - _td(days=1)).strftime("%Y-%m-%d")
                result["next_date"] = (dt_sel + _td(days=1)).strftime("%Y-%m-%d")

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

            if selected_date and start_ts is not None and end_ts is not None:
                r_where, r_params = "ts >= ? AND ts < ?", (start_ts, end_ts)
            else:
                r_where, r_params = "ts >= ?", (int(time.time()) - (days * 86400),)

            tot_d = cur.execute(f"SELECT COUNT(*) FROM routing_log WHERE {r_where}", r_params).fetchone()[0]
            fo_d = cur.execute(
                f"SELECT COUNT(*) FROM routing_log WHERE {r_where} AND (failover_used = 1 OR outcome = 'failover')",
                r_params,
            ).fetchone()[0]
            avg_d = cur.execute(f"SELECT AVG(decision_ms) FROM routing_log WHERE {r_where}", r_params).fetchone()[0]
            top_r = cur.execute(
                f"SELECT resolved, COUNT(*) as cnt FROM routing_log WHERE {r_where} GROUP BY resolved ORDER BY cnt DESC LIMIT 6",
                r_params,
            ).fetchall()
            result["smart_router_summary"] = {
                "total_decisions": tot_d,
                "failovers": fo_d,
                "avg_decision_ms": round(avg_d or 0.0, 2),
                "top_routed": [{"model": r[0], "count": r[1]} for r in top_r],
            }
    except Exception as exc:
        result["error"] = str(exc)

    return result


def get_model_detail(model_id: str) -> dict:
    meta = registry.get_model(model_id) or {}
    prov_type = meta.get("provider_type")
    prof = registry.get_free_tier_profile(prov_type, model_id) if prov_type else None
    health_obj = smart_router._health_registry.get(model_id)

    lim_parts = []
    if prof:
        if prof.get("rpm_limit"):
            lim_parts.append(f"{prof['rpm_limit']} RPM")
        if prof.get("rpd_limit"):
            lim_parts.append(f"{prof['rpd_limit']} RPD")
        if prof.get("tpm_limit"):
            lim_parts.append(f"{prof['tpm_limit']} TPM")
        if prof.get("itpm_limit"):
            lim_parts.append(f"{prof['itpm_limit']} ITPM")
        if prof.get("otpm_limit"):
            lim_parts.append(f"{prof['otpm_limit']} OTPM")

    ep_kind = meta.get("endpoint_kind", "chat")
    caps = meta.get("capabilities") or {}
    detail: dict = {
        "id": model_id,
        "display_name": meta.get("display_name") or model_id,
        "developer": meta.get("owned_by") or "--",
        "provider": providers.get_provider_name(prov_type) if prov_type else "--",
        "tier": _compute_model_tier(model_id, ep_kind, int(meta.get("context_window") or 0), meta.get("status", "active")),
        "iq_score": None,
        "rank": None,
        "gateway_priority": None,
        "description": (prof or {}).get("evidence_note") or meta.get("provider_constraints") or "",
        "skills": _build_skills_list(ep_kind, caps),
        "speed_tps": 0,
        "speed": "--",
        "daily_limit": (prof or {}).get("rpd_limit") or 0,
        "minute_limit": f"{prof['rpm_limit']} RPM" if (prof and prof.get("rpm_limit")) else "--",
        "limits": " | ".join(lim_parts) if lim_parts else "--",
        "metadata": {
            **meta,
            "max_output": meta.get("max_output") or meta.get("max_output_tokens") or 0,
            "capabilities": caps,
        },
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
        matrix = quota_tracker.get_quota_matrix()
        mat_map = {}
        for ch_m in matrix.get("channels", []):
            for m in ch_m.get("models", []):
                mat_map[(ch_m["id"], m["model_id"])] = m

        with db_connection() as conn:
            cur = conn.cursor()
            cur.execute(
                """SELECT c.id, c.name, c.type, c.status, cml.entitlement,
                          cml.rpm_limit, cml.rpd_limit, cml.tpm_limit, cml.itpm_limit, cml.otpm_limit,
                          cml.limit_source, cml.evidence_note
                   FROM channel_model_limits cml
                   JOIN channels c ON c.id = cml.channel_id
                   WHERE cml.model_id = ?
                   ORDER BY c.id ASC""",
                (model_id,),
            )
            for ch_id, ch_name, ch_type, ch_status, ent, rpm, rpd, tpm, itpm, otpm, src, note in cur.fetchall():
                qm = mat_map.get((ch_id, model_id), {})
                detail["channels"].append({
                    "id": ch_id,
                    "name": ch_name,
                    "provider": _channel_type_to_provider(ch_type, model_id),
                    "status": "Active" if ch_status == 1 else "Disabled",
                    "entitlement": ent,
                    "rpm_limit": rpm,
                    "rpd_limit": rpd,
                    "tpm_limit": tpm,
                    "itpm_limit": itpm,
                    "otpm_limit": otpm,
                    "limit_source": src,
                    "evidence_note": note,
                    "runtime_state": qm.get("state", "OK"),
                    "remaining_rpd": qm.get("remaining_rpd"),
                    "used_rpm_60s": qm.get("used_rpm_60s", 0),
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
                       l.prompt_tokens, l.completion_tokens, l.use_time, l.is_stream,
                       COALESCE(l.request_id, ''), COALESCE(l.cache_hit, 0),
                       COALESCE(l.usage_estimated, 0), l.ttft_ms
                FROM logs l
                LEFT JOIN channels c ON l.channel_id = c.id
                WHERE l.model_name = ?
                ORDER BY l.id DESC LIMIT 15
            """, (model_id,)).fetchall()
            for r in rows:
                detail["recent_logs"].append({
                    "time": r[0], "channel": r[1], "prompt_tokens": r[2],
                    "completion_tokens": r[3], "latency_sec": round(r[4], 2), "is_stream": bool(r[5]),
                    "request_id": r[6], "cache_hit": bool(r[7]), "usage_estimated": bool(r[8]),
                    "ttft_ms": round(float(r[9]), 1) if r[9] is not None else None,
                })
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
            "limit": live.get("telemetry", {}).get("groq_tpm_limit", 0),
        } if "Groq" in provider_name else None,
    }
