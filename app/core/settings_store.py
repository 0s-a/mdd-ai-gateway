"""
Dynamic Gateway Settings Store backed by `settings` table in mdd_gateway.db
with an in-memory cache for zero-overhead reads on every request.
"""

import json
import time
from typing import Any

from app.core.database import get_connection, init_db

DEFAULTS: dict[str, Any] = {
    # Smart Router
    "large_ctx_threshold": 6000,
    "groq_tpm_safe_limit": 6500,
    "ttft_slow_threshold_ms": 3500.0,
    # Circuit Breaker & Quota Gate
    "cb_failure_threshold": 2,
    "cb_cooldown_sec": 60.0,
    "quota_safety_ratio": 0.80,
    # Response Cache
    "cache_enabled": True,
    "cache_ttl_sec": 300.0,
    # Security
    "secret_redaction_enabled": True,
    "require_valid_token": False,
    # Log Retention
    "log_retention_days": 30,
    "error_retention_days": 14,
}

_CACHE: dict[str, Any] | None = None


def get_all_settings(force_reload: bool = False) -> dict[str, Any]:
    global _CACHE
    if _CACHE is not None and not force_reload:
        return dict(_CACHE)

    init_db()
    merged = dict(DEFAULTS)
    try:
        conn = get_connection()
        rows = conn.execute("SELECT key, value FROM settings").fetchall()
        conn.close()
        for k, v in rows:
            if k in DEFAULTS:
                try:
                    merged[k] = json.loads(v)
                except Exception:
                    merged[k] = v
    except Exception:
        pass

    _CACHE = merged
    return dict(merged)


def get_setting(key: str) -> Any:
    return get_all_settings().get(key, DEFAULTS.get(key))


def update_settings(updates: dict[str, Any]) -> dict[str, Any]:
    global _CACHE
    init_db()
    now = int(time.time())
    conn = get_connection()
    cur = conn.cursor()

    for k, v in updates.items():
        if k not in DEFAULTS:
            continue
        default_val = DEFAULTS[k]
        if isinstance(default_val, bool):
            val = bool(v)
        elif isinstance(default_val, int):
            val = int(v)
        elif isinstance(default_val, float):
            val = float(v)
        else:
            val = str(v)

        cur.execute(
            """INSERT INTO settings (key, value, updated_at)
               VALUES (?, ?, ?)
               ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at""",
            (k, json.dumps(val), now),
        )

    conn.commit()
    conn.close()
    _CACHE = None
    return get_all_settings(force_reload=True)
