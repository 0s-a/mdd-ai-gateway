"""
خدمات القياس والمراقبة اللحظية (Telemetry, Quotas, Logs & Playground)
"""

import glob
import os
import re
import sqlite3
import time
import httpx

from app.config import DB_PATH, LOG_DIR, MASTER_TOKEN, NEW_API_BASE
from app.core.models_catalog import MODEL_SPECS
from app.core import smart_router, metadata_loader

try:
    import quota_monitor
except ImportError:
    quota_monitor = None


def get_recent_errors(limit: int = 15) -> list[dict]:
    """استخراج أحدث الأخطاء من ملف سجل محرك New-API"""
    errors = []
    try:
        files = sorted(glob.glob(os.path.join(LOG_DIR, "oneapi-*.log")))
        if not files:
            return []
        with open(files[-1], "r", encoding="utf-8", errors="ignore") as f:
            lines = f.readlines()[-600:]
        for line in reversed(lines):
            if "[ERR]" in line or "bad response status code" in line:
                m_time = re.search(r"(\d{4}/\d{2}/\d{2}\s*-\s*\d{2}:\d{2}:\d{2})", line)
                m_ch = re.search(r"channel\s*#?(\d+)", line)
                m_code = re.search(r"status[_\s]*code[:=]\s*(\d{3})", line)
                msg_part = line.split(":", 3)[-1].strip() if ":" in line else line.strip()
                errors.append({
                    "time": m_time.group(1) if m_time else "",
                    "channel": f"Ch #{m_ch.group(1)}" if m_ch else "Gateway",
                    "status_code": m_code.group(1) if m_code else "ERR",
                    "message": msg_part[:140],
                })
                if len(errors) >= limit:
                    break
    except Exception:
        pass
    return errors


async def check_new_api_health(client: httpx.AsyncClient) -> dict:
    """فحص سلامة المحرك وسرعة استجابته بشكل غير متزامن (Async)"""
    start = time.time()
    try:
        resp = await client.get(
            f"{NEW_API_BASE}/models",
            headers={"Authorization": f"Bearer {MASTER_TOKEN}"},
            timeout=3.0,
        )
        resp.raise_for_status()
        elapsed = round((time.time() - start) * 1000, 1)
        data = resp.json()
        return {
            "status": "online",
            "latency_ms": elapsed,
            "models_count": len(data.get("data", [])),
        }
    except Exception as e:
        return {"status": "error", "error": str(e), "latency_ms": -1}


async def get_live_metrics(client: httpx.AsyncClient) -> dict:
    """تجميع كافة البيانات والإحصائيات الحية من قاعدة البيانات والمحرك"""
    report = (
        quota_monitor.get_quota_report()
        if quota_monitor
        else {"totals": {}, "providers": {}, "resets": {}}
    )
    backend_health = await check_new_api_health(client)

    telemetry = {
        "recent_logs": [],
        "recent_errors": [],
        "prompt_tokens_today": 0,
        "completion_tokens_today": 0,
        "total_tokens_today": 0,
        "req_count_today": 0,
        "avg_latency_sec": 0,
        "success_rate": 100.0,
        "saved_usd_today": 0.0,
        "saved_sar_today": 0.0,
        "groq_tpm_used": 0,
        "groq_tpm_limit": 8000,
        "groq_tpm_remaining": 8000,
        "total_channels": 0,
        "active_channels": 0,
        "available_models": {},
        "models_catalog": [],
        "hourly_chart": [],
        "models_distribution": [],
    }

    if os.path.exists(DB_PATH):
        try:
            conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
            cursor = conn.cursor()

            # 0. إحصائيات القنوات والنماذج المتاحة
            cursor.execute(
                "SELECT COUNT(*), COALESCE(SUM(CASE WHEN status=1 THEN 1 ELSE 0 END), 0) FROM channels;"
            )
            ch_stats = cursor.fetchone()
            if ch_stats:
                telemetry["total_channels"] = ch_stats[0]
                telemetry["active_channels"] = ch_stats[1]

            cursor.execute("SELECT type, models FROM channels WHERE status = 1;")
            type_names = {24: "Google Gemini", 1: "Groq Cloud", 20: "OpenRouter"}
            avail_map = {}
            all_active_models = []
            for ch_type, ch_models in cursor.fetchall():
                pname = type_names.get(ch_type, f"Provider #{ch_type}")
                if pname not in avail_map:
                    avail_map[pname] = []
                if ch_models:
                    for m in ch_models.split(","):
                        m = m.strip()
                        if m:
                            if (m, pname) not in all_active_models:
                                all_active_models.append((m, pname))
                            if (
                                m not in avail_map[pname]
                                and "whisper" not in m
                                and "orpheus" not in m
                            ):
                                avail_map[pname].append(m)
            telemetry["available_models"] = {"MDD Smart Router": ["mdd-auto"], **avail_map}

            # الاستخدام اليومي لكل نموذج
            cursor.execute("""
                SELECT model_name, COUNT(*), COALESCE(SUM(prompt_tokens + completion_tokens), 0)
                FROM logs 
                WHERE created_at >= strftime('%s', 'now', 'start of day')
                GROUP BY model_name;
            """)
            today_model_usage = {
                r[0]: {"reqs": r[1], "tokens": r[2]} for r in cursor.fetchall()
            }

            # بناء كتالوج النماذج الشامل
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
                    "skills": spec.get("skills", ["عام"]),
                    "description": spec.get("description", ""),
                    "capabilities": meta.get("capabilities", {}),
                    "pricing_per_1m": meta.get("pricing_per_1m", {"input": 0.0, "output": 0.0}),
                    "reqs_today": usage["reqs"],
                    "tokens_today": usage["tokens"],
                })
            catalog.sort(key=lambda x: x["rank"])
            telemetry["models_catalog"] = catalog

            # 1. إحصائيات التوكنات لليوم الحالي
            cursor.execute("""
                SELECT 
                    COUNT(*), 
                    COALESCE(SUM(prompt_tokens), 0), 
                    COALESCE(SUM(completion_tokens), 0),
                    COALESCE(AVG(use_time), 0)
                FROM logs 
                WHERE created_at >= strftime('%s', 'now', 'start of day');
            """)
            row = cursor.fetchone()
            if row:
                telemetry["req_count_today"] = row[0]
                telemetry["prompt_tokens_today"] = row[1]
                telemetry["completion_tokens_today"] = row[2]
                telemetry["total_tokens_today"] = row[1] + row[2]
                telemetry["avg_latency_sec"] = round(row[3], 2)

            # 2. التوزيع الساعي لحركة الطلبات اليومية
            cursor.execute("""
                SELECT 
                    strftime('%H:00', created_at, 'unixepoch', 'localtime') as hr,
                    COUNT(*),
                    COALESCE(SUM(prompt_tokens + completion_tokens), 0)
                FROM logs 
                WHERE created_at >= strftime('%s', 'now', 'start of day')
                GROUP BY hr 
                ORDER BY hr ASC;
            """)
            for h in cursor.fetchall():
                telemetry["hourly_chart"].append({
                    "hour": h[0],
                    "requests": h[1],
                    "tokens": h[2],
                })

            # 3. توزيع الاستهلاك بين النماذج
            cursor.execute("""
                SELECT 
                    model_name,
                    COUNT(*) as cnt,
                    COALESCE(SUM(prompt_tokens + completion_tokens), 0) as toks
                FROM logs 
                WHERE created_at >= strftime('%s', 'now', 'start of day')
                GROUP BY model_name 
                ORDER BY cnt DESC 
                LIMIT 6;
            """)
            for m in cursor.fetchall():
                telemetry["models_distribution"].append({
                    "model": m[0] or "Unknown",
                    "count": m[1],
                    "tokens": m[2],
                })

            # 4. استهلاك الدقيقة اللحظية + Groq Live TPM
            cursor.execute("""
                SELECT channel_id, COUNT(*) 
                FROM logs 
                WHERE created_at >= (strftime('%s', 'now') - 60) 
                GROUP BY channel_id;
            """)
            minute_usage_map = {r[0]: r[1] for r in cursor.fetchall()}

            cursor.execute("""
                SELECT COALESCE(SUM(prompt_tokens + completion_tokens), 0)
                FROM logs
                WHERE channel_id = 2 AND created_at >= (strftime('%s', 'now') - 60);
            """)
            groq_tpm_row = cursor.fetchone()
            groq_tpm_used = groq_tpm_row[0] if groq_tpm_row else 0
            telemetry["groq_tpm_used"] = groq_tpm_used
            telemetry["groq_tpm_remaining"] = max(0, 8000 - groq_tpm_used)

            for _, prov in report.get("providers", {}).items():
                p_used_min = 0
                channels = prov.get("channels", [])
                ch_count = max(1, len(channels))
                ch_default_rpm = prov.get("total_rpm_limit", 15) // ch_count

                for ch in channels:
                    ch_id = ch["id"]
                    ch_used_min = minute_usage_map.get(ch_id, 0)
                    ch["used_minute"] = ch_used_min
                    ch["limit_rpm"] = ch_default_rpm
                    ch["remaining_minute"] = max(0, ch_default_rpm - ch_used_min)
                    p_used_min += ch_used_min

                prov["used_minute"] = p_used_min
                prov["remaining_minute"] = max(
                    0, prov.get("total_rpm_limit", 15) - p_used_min
                )

            # 5. سجل العمليات الحية
            cursor.execute("""
                SELECT 
                    datetime(l.created_at, 'unixepoch', 'localtime') as req_time,
                    l.model_name,
                    COALESCE(NULLIF(l.channel_name, ''), c.name, '--') as ch_name,
                    l.prompt_tokens,
                    l.completion_tokens,
                    l.use_time,
                    l.is_stream
                FROM logs l
                LEFT JOIN channels c ON l.channel_id = c.id
                ORDER BY l.id DESC 
                LIMIT 30;
            """)
            for l in cursor.fetchall():
                telemetry["recent_logs"].append({
                    "time": l[0],
                    "model": l[1] or "--",
                    "channel": l[2] or "--",
                    "prompt_tokens": l[3],
                    "completion_tokens": l[4],
                    "total_tokens": l[3] + l[4],
                    "latency_sec": round(l[5], 2),
                    "is_stream": bool(l[6]),
                })

            conn.close()
        except Exception as e:
            telemetry["db_error"] = str(e)

    # القيمة المالية الموفرة اليوم
    p_toks = telemetry["prompt_tokens_today"]
    c_toks = telemetry["completion_tokens_today"]
    saved_usd = round((p_toks / 1_000_000) * 3.0 + (c_toks / 1_000_000) * 15.0, 2)
    telemetry["saved_usd_today"] = saved_usd
    telemetry["saved_sar_today"] = round(saved_usd * 3.75, 2)

    # رصد الأخطاء ونسبة النجاح
    recent_errs = get_recent_errors(limit=15)
    telemetry["recent_errors"] = recent_errs
    total_reqs = telemetry["req_count_today"]
    telemetry["success_rate"] = round(
        (total_reqs / max(1, total_reqs + len(recent_errs))) * 100, 1
    )

    # ترتيب المزودين بشكل منطقي ثابت (Gemini أولاً، ثم Groq، ثم OpenRouter الطوارئ)
    preferred_order = ["Google Gemini", "Groq Cloud", "OpenRouter"]
    ordered_providers = {}
    for pname in preferred_order:
        if pname in report.get("providers", {}):
            ordered_providers[pname] = report["providers"][pname]
    for pname, pval in report.get("providers", {}).items():
        if pname not in ordered_providers:
            ordered_providers[pname] = pval
    report["providers"] = ordered_providers

    report["backend"] = backend_health
    report["telemetry"] = telemetry
    report["smart_router"] = smart_router.get_routing_stats()
    return report


async def test_model_chat(
    client: httpx.AsyncClient, model: str, user_message: str
) -> dict:
    """إرسال طلب فحص تجريبي غير متزامن للنموذج (مع دعم mdd-auto)."""
    start_time = time.time()
    messages = [{"role": "user", "content": user_message}]
    resolved_model = model
    row_id = 0

    if model == "mdd-auto":
        resolved_model, _, row_id = await smart_router.pick_model(
            messages=messages, has_tools=False, http_client=client
        )

    payload = {
        "model": resolved_model,
        "messages": messages,
        "max_tokens": 200,
        "temperature": 0.3,
    }
    try:
        resp = await client.post(
            f"{NEW_API_BASE}/chat/completions",
            json=payload,
            headers={"Authorization": f"Bearer {MASTER_TOKEN}"},
            timeout=20.0,
        )
        elapsed_ms = round((time.time() - start_time) * 1000, 1)
        if resp.status_code != 200:
            if row_id:
                smart_router.update_routing_outcome(row_id, "error")
            return {
                "success": False,
                "status_code": resp.status_code,
                "latency_ms": elapsed_ms,
                "error": resp.text,
            }
        if row_id:
            smart_router.update_routing_outcome(row_id, "success")
        res_json = resp.json()
        choice = res_json.get("choices", [{}])[0].get("message", {})
        usage = res_json.get("usage", {})
        return {
            "success": True,
            "latency_ms": elapsed_ms,
            "model": res_json.get("model", resolved_model),
            "reply": choice.get("content", "(No content)"),
            "prompt_tokens": usage.get("prompt_tokens", 0),
            "completion_tokens": usage.get("completion_tokens", 0),
            "total_tokens": usage.get("total_tokens", 0),
        }
    except Exception as e:
        if row_id:
            smart_router.update_routing_outcome(row_id, "error")
        elapsed_ms = round((time.time() - start_time) * 1000, 1)
        return {"success": False, "latency_ms": elapsed_ms, "error": str(e)}


def _calc_model_cost(model_id: str, prompt_toks: int, comp_toks: int) -> float:
    """يحسب القيمة المالية المرجعية بالدولار اعتماداً على تسعير models_metadata الرسمي."""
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
    if spec:
        return spec.get("provider", "--")
    return "--"


def get_usage_analytics(days: int = 7, date_str: str | None = None) -> dict:
    """تحليلات الاستخدام عبر الفترة الزمنية (1 / 7 / 30 يوماً) أو ليوم محدد (YYYY-MM-DD)."""
    from datetime import datetime as _dt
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
        "smart_router_summary": {
            "total_decisions": 0,
            "failovers": 0,
            "avg_decision_ms": 0.0,
            "top_routed": [],
        },
    }

    if not os.path.exists(DB_PATH):
        return result

    try:
        conn = sqlite3.connect(DB_PATH, timeout=3.0)
        cur = conn.cursor()

        if selected_date and start_ts is not None and end_ts is not None:
            where_clause = f"l.created_at >= {start_ts} AND l.created_at < {end_ts}"
        elif days == 1:
            where_clause = "l.created_at >= strftime('%s', 'now', 'start of day', 'localtime')"
        else:
            where_clause = f"l.created_at >= (strftime('%s', 'now') - {days * 86400})"

        # 1. تفصيل حسب النموذج والمزود لحساب التكلفة بدقة
        cur.execute(f"""
            SELECT
                l.model_name,
                c.type,
                COUNT(*) as reqs,
                COALESCE(SUM(l.prompt_tokens), 0) as p_toks,
                COALESCE(SUM(l.completion_tokens), 0) as c_toks,
                COALESCE(AVG(l.use_time), 0) as avg_lat
            FROM logs l
            LEFT JOIN channels c ON l.channel_id = c.id
            WHERE {where_clause}
            GROUP BY l.model_name, c.type
            ORDER BY reqs DESC;
        """)

        model_agg: dict[str, dict] = {}
        prov_agg: dict[str, dict] = {}
        total_reqs = 0
        total_p = 0
        total_c = 0
        weighted_lat = 0.0
        total_saved = 0.0

        for m_name, ch_type, reqs, p_toks, c_toks, avg_lat in cur.fetchall():
            m_id = m_name or "--"
            prov = _channel_type_to_provider(ch_type, m_id)
            cost = _calc_model_cost(m_id, p_toks, c_toks)

            total_reqs += reqs
            total_p += p_toks
            total_c += c_toks
            weighted_lat += (avg_lat or 0.0) * reqs
            total_saved += cost

            if m_id not in model_agg:
                model_agg[m_id] = {
                    "model": m_id,
                    "provider": prov,
                    "requests": 0,
                    "prompt_tokens": 0,
                    "completion_tokens": 0,
                    "total_tokens": 0,
                    "avg_latency_sec": 0.0,
                    "_lat_sum": 0.0,
                    "saved_usd": 0.0,
                }
            ma = model_agg[m_id]
            ma["requests"] += reqs
            ma["prompt_tokens"] += p_toks
            ma["completion_tokens"] += c_toks
            ma["total_tokens"] += (p_toks + c_toks)
            ma["_lat_sum"] += (avg_lat or 0.0) * reqs
            ma["saved_usd"] += cost

            if prov not in prov_agg:
                prov_agg[prov] = {
                    "provider": prov,
                    "requests": 0,
                    "prompt_tokens": 0,
                    "completion_tokens": 0,
                    "total_tokens": 0,
                    "saved_usd": 0.0,
                }
            pa = prov_agg[prov]
            pa["requests"] += reqs
            pa["prompt_tokens"] += p_toks
            pa["completion_tokens"] += c_toks
            pa["total_tokens"] += (p_toks + c_toks)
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
            "avg_latency_sec": round(weighted_lat / max(1, total_reqs), 2),
            "saved_usd": round(total_saved, 4),
        }

        # 2. السلسلة الزمنية (بالساعة ليوم واحد/محدد، وباليوم لأكثر من يوم)
        is_hourly = bool(selected_date or days == 1)
        time_fmt = "%H:00" if is_hourly else "%m-%d"
        cur.execute(f"""
            SELECT
                strftime('{time_fmt}', l.created_at, 'unixepoch', 'localtime') as bucket,
                strftime('%Y-%m-%d', l.created_at, 'unixepoch', 'localtime') as full_date,
                COUNT(*) as reqs,
                COALESCE(SUM(l.prompt_tokens + l.completion_tokens), 0) as toks
            FROM logs l
            WHERE {where_clause}
            GROUP BY bucket
            ORDER BY MIN(l.created_at) ASC;
        """)
        for b, fdate, reqs, toks in cur.fetchall():
            result["timeline"].append({
                "label": b,
                "date": None if is_hourly else fdate,
                "requests": reqs,
                "tokens": toks,
            })

        conn.close()
    except Exception as exc:
        result["error"] = str(exc)

    # 3. إحصاءات Smart Router لنفس الفترة من mdd_routing.db
    try:
        r_conn = smart_router._get_routing_db()
        if selected_date and start_ts is not None and end_ts is not None:
            r_where = "ts >= ? AND ts < ?"
            r_params: tuple = (start_ts, end_ts)
        else:
            since_ts = int(time.time()) - (days * 86400)
            r_where = "ts >= ?"
            r_params = (since_ts,)

        tot_d = r_conn.execute(
            f"SELECT COUNT(*) FROM routing_log WHERE {r_where}", r_params
        ).fetchone()[0]
        fo_d = r_conn.execute(
            f"SELECT COUNT(*) FROM routing_log WHERE {r_where} AND outcome='failover'",
            r_params,
        ).fetchone()[0]
        avg_d = r_conn.execute(
            f"SELECT AVG(decision_ms) FROM routing_log WHERE {r_where}", r_params
        ).fetchone()[0]
        top_r = r_conn.execute(
            f"""SELECT resolved, COUNT(*) as cnt FROM routing_log
               WHERE {r_where} GROUP BY resolved ORDER BY cnt DESC LIMIT 6""",
            r_params,
        ).fetchall()
        result["smart_router_summary"] = {
            "total_decisions": tot_d,
            "failovers": fo_d,
            "avg_decision_ms": round(avg_d or 0.0, 2),
            "top_routed": [{"model": r[0], "count": r[1]} for r in top_r],
        }
    except Exception:
        pass

    return result


def get_model_detail(model_id: str) -> dict:
    """تفاصيل نموذج واحد: الميتاداتا الرسمية + الصحة الحية + القنوات + سجل الاستخدام."""
    meta = metadata_loader.get_model_metadata(model_id) or {}
    spec = MODEL_SPECS.get(model_id, {})

    # صحة الدائرة و TTFT من smart_router
    health_obj = smart_router._health_registry.get(model_id)
    cb_state = health_obj.state if health_obj else "CLOSED"
    ttft_ms = health_obj.ttft_ema_ms if health_obj else None
    cb_success = health_obj.total_success if health_obj else 0
    cb_failures = health_obj.total_failures if health_obj else 0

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
            "circuit_state": cb_state,
            "ttft_ms": ttft_ms,
            "total_success": cb_success,
            "total_failures": cb_failures,
        },
        "usage": {
            "today_requests": 0,
            "today_tokens": 0,
            "week_requests": 0,
            "week_tokens": 0,
            "avg_latency_sec": 0.0,
            "saved_usd_7d": 0.0,
        },
        "channels": [],
        "recent_logs": [],
    }

    if not os.path.exists(DB_PATH):
        return detail

    try:
        conn = sqlite3.connect(DB_PATH, timeout=3.0)
        cur = conn.cursor()

        # القنوات التي تخدم هذا النموذج
        cur.execute("SELECT id, name, type, status, models FROM channels ORDER BY id ASC")
        for ch_id, ch_name, ch_type, ch_status, ch_models in cur.fetchall():
            models_set = {m.strip() for m in (ch_models or "").split(",") if m.strip()}
            if model_id in models_set:
                detail["channels"].append({
                    "id": ch_id,
                    "name": ch_name or f"Channel #{ch_id}",
                    "provider": _channel_type_to_provider(ch_type, model_id),
                    "status": "Active" if ch_status == 1 else "Disabled",
                })

        # إحصائيات اليوم
        cur.execute("""
            SELECT COUNT(*), COALESCE(SUM(prompt_tokens + completion_tokens), 0)
            FROM logs
            WHERE model_name = ? AND created_at >= strftime('%s', 'now', 'start of day')
        """, (model_id,))
        r_today = cur.fetchone()
        if r_today:
            detail["usage"]["today_requests"] = r_today[0]
            detail["usage"]["today_tokens"] = r_today[1]

        # إحصائيات آخر 7 أيام
        cur.execute("""
            SELECT COUNT(*), COALESCE(SUM(prompt_tokens), 0), COALESCE(SUM(completion_tokens), 0), COALESCE(AVG(use_time), 0)
            FROM logs
            WHERE model_name = ? AND created_at >= (strftime('%s', 'now') - 604800)
        """, (model_id,))
        r_7d = cur.fetchone()
        if r_7d:
            detail["usage"]["week_requests"] = r_7d[0]
            detail["usage"]["week_tokens"] = r_7d[1] + r_7d[2]
            detail["usage"]["avg_latency_sec"] = round(r_7d[3], 2)
            detail["usage"]["saved_usd_7d"] = round(_calc_model_cost(model_id, r_7d[1], r_7d[2]), 4)

        # آخر 15 طلباً لهذا النموذج
        cur.execute("""
            SELECT
                datetime(l.created_at, 'unixepoch', 'localtime') as req_time,
                COALESCE(NULLIF(l.channel_name, ''), c.name, '--') as ch_name,
                l.prompt_tokens,
                l.completion_tokens,
                l.use_time,
                l.is_stream
            FROM logs l
            LEFT JOIN channels c ON l.channel_id = c.id
            WHERE l.model_name = ?
            ORDER BY l.id DESC
            LIMIT 15
        """, (model_id,))
        for r in cur.fetchall():
            detail["recent_logs"].append({
                "time": r[0],
                "channel": r[1],
                "prompt_tokens": r[2],
                "completion_tokens": r[3],
                "latency_sec": round(r[4], 2),
                "is_stream": bool(r[5]),
            })

        conn.close()
    except Exception as exc:
        detail["db_error"] = str(exc)

    return detail


async def get_provider_detail(client: httpx.AsyncClient, provider_name: str) -> dict:
    """تفاصيل مزود واحد: الحصص، القنوات، النماذج التابعة له، وأحدث الأخطاء."""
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
