"""
Quota & Reset Countdown Reporter backed by Foundation Schema & Quota Runtime State
(`channels`, `channel_model_limits`, `quota_runtime_state`, `providers`).
"""

import time

from app.core import providers, quota_tracker
from app.core.database import db_connection


def _calc_reset_countdowns() -> dict:
    _, _, g_str = providers.get_provider_reset_window(24)
    _, _, u_str = providers.get_provider_reset_window(1)
    return {
        "google": {"time_remaining": g_str},
        "utc_providers": {"time_remaining": u_str},
    }


def build_quota_report() -> dict:
    """Computes provider & per-channel factual quota views from foundation + runtime state."""
    quota_tracker.rollover_expired_states()
    resets = _calc_reset_countdowns()
    providers_out: dict[str, dict] = {}
    total_capacity_rpd = 0
    total_remaining_today = 0
    now_u = time.time()

    with db_connection() as conn:
        cur = conn.cursor()

        channels = cur.execute(
            """SELECT id, name, type, status, COALESCE(base_url, ''), priority,
                      tier, account_group, quota_scope, reset_timezone, expires_at
               FROM channels ORDER BY id ASC"""
        ).fetchall()

        limit_rows = cur.execute(
            """SELECT cml.channel_id, cml.model_id, cml.entitlement, cml.rpm_limit, cml.rpd_limit,
                      cml.tpm_limit, cml.itpm_limit, cml.otpm_limit, cml.limit_source,
                      COALESCE(mc.endpoint_kind, 'chat')
               FROM channel_model_limits cml
               LEFT JOIN models_catalog mc ON mc.model_id = cml.model_id"""
        ).fetchall()

        rt_rows = cur.execute(
            """SELECT channel_id, model_id, state, blocked_until, remaining_rpd, remaining_tpd, last_header_ts
               FROM quota_runtime_state"""
        ).fetchall()

        g_start_ts, _, _ = providers.get_provider_reset_window(24)
        u_start_ts, _, _ = providers.get_provider_reset_window(1)

        g_cm_map: dict[tuple[int, str], int] = {}
        g_used_map: dict[int, int] = {}
        for cid, mid, cnt in cur.execute(
            "SELECT channel_id, model_name, COUNT(*) FROM logs WHERE created_at >= ? GROUP BY channel_id, model_name",
            (g_start_ts,),
        ).fetchall():
            if cid is not None:
                g_cm_map[(cid, mid)] = cnt
                g_used_map[cid] = g_used_map.get(cid, 0) + cnt

        u_cm_map: dict[tuple[int, str], int] = {}
        u_used_map: dict[int, int] = {}
        for cid, mid, cnt in cur.execute(
            "SELECT channel_id, model_name, COUNT(*) FROM logs WHERE created_at >= ? GROUP BY channel_id, model_name",
            (u_start_ts,),
        ).fetchall():
            if cid is not None:
                u_cm_map[(cid, mid)] = cnt
                u_used_map[cid] = u_used_map.get(cid, 0) + cnt

    rt_map: dict[tuple[int, str], dict] = {}
    for cid, mid, st, blk, rem_rpd, rem_tpd, lh_ts in rt_rows:
        rt_map[(cid, mid)] = {
            "state": st or "OK",
            "blocked_until": blk,
            "remaining_rpd": rem_rpd,
            "remaining_tpd": rem_tpd,
            "last_header_ts": lh_ts,
        }

    ch_limits: dict[int, list[dict]] = {}
    for cid, mid, ent, rpm, rpd, tpm, itpm, otpm, src, ep_kind in limit_rows:
        ch_limits.setdefault(cid, []).append({
            "model_id": mid,
            "entitlement": ent,
            "rpm_limit": rpm,
            "rpd_limit": rpd,
            "tpm_limit": tpm,
            "itpm_limit": itpm,
            "otpm_limit": otpm,
            "limit_source": src,
            "endpoint_kind": ep_kind,
        })

    for cid, name, ctype, status, base_url, priority, tier, acct_group, q_scope, r_tz, exp_at in channels:
        pname = providers.get_provider_name(ctype)
        _, _, ch_countdown = providers.get_reset_window(r_tz or "UTC")
        if pname not in providers_out:
            providers_out[pname] = {
                "channels_count": 0,
                "total_rpd_limit": 0,
                "total_rpm_limit": 0,
                "remaining_today": 0,
                "reset_countdown": ch_countdown,
                "channels": [],
            }

        rows = ch_limits.get(cid, [])
        pool_row = next((r for r in rows if r["model_id"] == "*"), None)
        verified_chat = [
            r for r in rows if r["model_id"] != "*" and r["entitlement"] == "verified" and r["endpoint_kind"] == "chat"
        ]
        cycle_start = g_start_ts if ctype == 24 else u_start_ts
        logs_used_ch = g_used_map.get(cid, 0) if ctype == 24 else u_used_map.get(cid, 0)
        cm_used = g_cm_map if ctype == 24 else u_cm_map
        rt_pool = rt_map.get((cid, "*"))

        if pool_row:
            rpd_limit = pool_row["rpd_limit"] or 50
            rpm_limit = pool_row["rpm_limit"] or 20
            pool_blocked = rt_pool and rt_pool["state"] == "EXHAUSTED_DAILY" and (
                rt_pool["blocked_until"] is None or now_u < rt_pool["blocked_until"]
            )
            if pool_blocked:
                rem_rpd = 0
                used_today = max(logs_used_ch, rpd_limit)
            elif rt_pool and rt_pool["remaining_rpd"] is not None and rt_pool["last_header_ts"] and rt_pool["last_header_ts"] >= cycle_start:
                rem_rpd = max(0, int(rt_pool["remaining_rpd"]))
                used_today = max(logs_used_ch, max(0, rpd_limit - rem_rpd))
            else:
                used_today = logs_used_ch
                rem_rpd = max(0, rpd_limit - used_today)
        elif verified_chat:
            known_rpds = [r for r in verified_chat if r["rpd_limit"] is not None]
            known_rpms = [r["rpm_limit"] for r in verified_chat if r["rpm_limit"] is not None]
            rpd_limit = sum(r["rpd_limit"] for r in known_rpds) if known_rpds else 0
            rpm_limit = max(known_rpms) if known_rpms else 0
            used_today = logs_used_ch
            rem_total = 0
            for mr in known_rpds:
                mid = mr["model_id"]
                m_lim = int(mr["rpd_limit"])
                m_used = cm_used.get((cid, mid), 0)
                rt_m = rt_map.get((cid, mid))
                m_blocked = rt_m and rt_m["state"] in ("EXHAUSTED_DAILY", "QUOTA_ZERO") and (
                    rt_m["blocked_until"] is None or now_u < rt_m["blocked_until"]
                )
                if m_blocked:
                    m_rem = 0
                elif rt_m and rt_m["remaining_rpd"] is not None and rt_m["last_header_ts"] and rt_m["last_header_ts"] >= cycle_start:
                    m_rem = min(max(0, int(rt_m["remaining_rpd"])), max(0, m_lim - m_used))
                else:
                    m_rem = max(0, m_lim - m_used)
                rem_total += m_rem
            rem_rpd = rem_total if known_rpds else 0
        else:
            rpd_limit = 0
            rpm_limit = 0
            used_today = logs_used_ch
            rem_rpd = 0

        blocked_models = sum(
            1
            for r in verified_chat
            if (rt_map.get((cid, r["model_id"])) or {}).get("state", "OK") != "OK"
            and (
                (rt_map.get((cid, r["model_id"])) or {}).get("blocked_until") is None
                or now_u < (rt_map.get((cid, r["model_id"])) or {}).get("blocked_until", 0)
            )
        )
        runtime_state = rt_pool["state"] if (rt_pool and rt_pool["state"] != "OK" and (rt_pool["blocked_until"] is None or now_u < rt_pool["blocked_until"])) else "OK"

        is_active = status == 1
        prov = providers_out[pname]
        prov["channels_count"] += 1
        if is_active:
            prov["total_rpd_limit"] += rpd_limit
            prov["total_rpm_limit"] += rpm_limit
            prov["remaining_today"] += rem_rpd
            total_capacity_rpd += rpd_limit
            total_remaining_today += rem_rpd

        prov["channels"].append({
            "id": cid,
            "name": name,
            "type": ctype,
            "base_url": base_url or "",
            "models": ", ".join(r["model_id"] for r in verified_chat),
            "priority": priority or 10,
            "tier": tier,
            "account_group": acct_group,
            "quota_scope": q_scope,
            "reset_timezone": r_tz,
            "expires_at": exp_at,
            "status": "Active" if is_active else "Disabled",
            "limit_rpd": rpd_limit,
            "limit_rpm": rpm_limit,
            "used_today": used_today,
            "remaining_rpd": rem_rpd,
            "runtime_state": runtime_state,
            "blocked_models": blocked_models,
        })

    return {
        "providers": providers_out,
        "resets": resets,
        "totals": {
            "total_capacity_rpd": total_capacity_rpd,
            "total_remaining_today": total_remaining_today,
        },
    }
