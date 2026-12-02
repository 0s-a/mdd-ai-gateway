"""
Standalone Quota & Reset Countdown Calculator for mdd_gateway.db.
Removes external dependency on ai-gateway-hub/quota_monitor.py.
"""

from datetime import datetime, timedelta, timezone
from app.core.database import get_connection

_PROVIDER_NAMES = {
    24: "Google Gemini",
    1:  "Groq Cloud",
    20: "OpenRouter",
}


def _calc_reset_countdowns() -> dict:
    now_utc = datetime.now(timezone.utc)
    # Google Gemini resets at 08:00 UTC (11:00 Riyadh)
    g_reset = now_utc.replace(hour=8, minute=0, second=0, microsecond=0)
    if now_utc >= g_reset:
        g_reset += timedelta(days=1)
    g_rem = g_reset - now_utc
    g_str = f"{int(g_rem.total_seconds() // 3600):02d}:{int((g_rem.total_seconds() % 3600) // 60):02d}"

    # Groq & OpenRouter reset at 00:00 UTC (03:00 Riyadh)
    u_reset = (now_utc + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    u_rem = u_reset - now_utc
    u_str = f"{int(u_rem.total_seconds() // 3600):02d}:{int((u_rem.total_seconds() % 3600) // 60):02d}"

    return {
        "google": {"time_remaining": g_str},
        "utc_providers": {"time_remaining": u_str},
    }


def build_quota_report() -> dict:
    """Computes live provider & per-channel quotas directly from mdd_gateway.db."""
    resets = _calc_reset_countdowns()
    providers: dict[str, dict] = {}
    total_capacity_rpd = 0
    total_remaining_today = 0

    conn = get_connection()
    cur = conn.cursor()

    cur.execute(
        "SELECT id, name, type, status, rpm_limit, rpd_limit, COALESCE(base_url, ''), models, priority FROM channels ORDER BY id ASC"
    )
    channels = cur.fetchall()

    # Daily usage per channel
    # Google Gemini resets at 08:00 UTC; others at 00:00 UTC
    now_utc = datetime.now(timezone.utc)
    g_start = now_utc.replace(hour=8, minute=0, second=0, microsecond=0)
    if now_utc < g_start:
        g_start -= timedelta(days=1)
    u_start = now_utc.replace(hour=0, minute=0, second=0, microsecond=0)

    cur.execute(
        "SELECT channel_id, COUNT(*) FROM logs WHERE created_at >= ? GROUP BY channel_id",
        (int(g_start.timestamp()),),
    )
    g_used_map = {r[0]: r[1] for r in cur.fetchall()}

    cur.execute(
        "SELECT channel_id, COUNT(*) FROM logs WHERE created_at >= ? GROUP BY channel_id",
        (int(u_start.timestamp()),),
    )
    u_used_map = {r[0]: r[1] for r in cur.fetchall()}

    conn.close()

    for cid, name, ctype, status, rpm_limit, rpd_limit, base_url, models_str, priority in channels:
        pname = _PROVIDER_NAMES.get(ctype, f"Provider #{ctype}")
        if pname not in providers:
            providers[pname] = {
                "channels_count": 0,
                "total_rpd_limit": 0,
                "total_rpm_limit": 0,
                "remaining_today": 0,
                "reset_countdown": resets["google"]["time_remaining"] if ctype == 24 else resets["utc_providers"]["time_remaining"],
                "channels": [],
            }

        used_today = g_used_map.get(cid, 0) if ctype == 24 else u_used_map.get(cid, 0)
        rem_rpd = max(0, (rpd_limit or 1500) - used_today)
        is_active = status == 1

        prov = providers[pname]
        prov["channels_count"] += 1
        if is_active:
            prov["total_rpd_limit"] += (rpd_limit or 1500)
            prov["total_rpm_limit"] += (rpm_limit or 15)
            prov["remaining_today"] += rem_rpd
            total_capacity_rpd += (rpd_limit or 1500)
            total_remaining_today += rem_rpd

        prov["channels"].append({
            "id": cid,
            "name": name,
            "type": ctype,
            "base_url": base_url or "",
            "models": models_str or "",
            "priority": priority or 10,
            "status": "Active" if is_active else "Disabled",
            "limit_rpd": rpd_limit or 1500,
            "limit_rpm": rpm_limit or 15,
            "used_today": used_today,
            "remaining_rpd": rem_rpd,
        })

    return {
        "providers": providers,
        "resets": resets,
        "totals": {
            "total_capacity_rpd": total_capacity_rpd,
            "total_remaining_today": total_remaining_today,
        },
    }
