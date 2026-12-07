"""
Legacy one-time migration reference from New-API (`one-api.db`) into Foundation Schema (`mdd_gateway.db`).
"""

import hashlib
import sqlite3
import sys
import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from app.config import DB_PATH
from app.core import discovery, providers
from app.core.database import MDD_DB_PATH, get_connection, init_db


def migrate():
    init_db()
    src_path = Path(DB_PATH)
    if not src_path.exists():
        print(f"Source DB not found: {src_path}")
        return

    src = sqlite3.connect(f"file:{src_path}?mode=ro", uri=True, timeout=5.0)
    dst = get_connection()
    dcur = dst.cursor()

    ch_rows = src.execute(
        "SELECT id, name, type, key, status, priority, created_time FROM channels"
    ).fetchall()
    ch_migrated = 0
    for cid, name, ctype, key, status, prio, ctime in ch_rows:
        prov = providers.get_provider(ctype)
        clean_key = (key or "").strip()
        fp = hashlib.sha256(clean_key.encode("utf-8")).hexdigest()[:8] if clean_key else ""
        slug = prov.slug if prov else f"provider_{ctype}"
        q_scope = prov.quota_scope if prov else "per_model"
        r_tz = prov.reset_timezone if prov else "UTC"
        dcur.execute(
            """INSERT OR REPLACE INTO channels (
                   id, name, type, key, key_fingerprint, base_url,
                   tier, account_group, quota_scope, reset_timezone,
                   status, priority, created_at
               ) VALUES (?, ?, ?, ?, ?, '', 'free', ?, ?, ?, ?, ?, ?)""",
            (
                cid,
                name or f"Channel #{cid}",
                ctype,
                clean_key,
                fp,
                f"{slug}_ch{cid}_{fp}",
                q_scope,
                r_tz,
                status,
                prio or 10,
                ctime or int(time.time()),
            ),
        )
        ch_migrated += 1

    existing_logs = dcur.execute("SELECT COUNT(*) FROM logs").fetchone()[0]
    logs_migrated = 0
    if existing_logs == 0:
        log_rows = src.execute(
            """SELECT l.id, l.model_name, l.channel_id,
                      COALESCE(NULLIF(l.channel_name, ''), c.name, '--'),
                      l.prompt_tokens, l.completion_tokens, l.use_time, l.is_stream, l.created_at
               FROM logs l
               LEFT JOIN channels c ON l.channel_id = c.id
               ORDER BY l.id ASC"""
        ).fetchall()
        dcur.executemany(
            """INSERT OR IGNORE INTO logs
               (id, model_name, channel_id, channel_name, prompt_tokens, completion_tokens, use_time, is_stream, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            log_rows,
        )
        logs_migrated = len(log_rows)

    src.close()
    dst.commit()
    dst.close()
    discovery.seed_foundation_from_ssot()
    print(f"Migrated to {MDD_DB_PATH}: channels={ch_migrated}, logs={logs_migrated}")


if __name__ == "__main__":
    migrate()
