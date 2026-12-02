"""
Safe read-only migration from New-API (one-api.db) & mdd_routing.db
into standalone data/mdd_gateway.db.
Does not modify or lock source databases.
"""

import sqlite3
import sys
import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from app.config import DB_PATH
from app.core.database import MDD_DB_PATH, get_connection, init_db

_DEFAULT_LIMITS = {
    24: (15, 1500),   # Google Gemini per channel
    1: (30, 14400),   # Groq Cloud
    20: (20, 50),     # OpenRouter free
}


def migrate():
    init_db()
    src_path = Path(DB_PATH)
    if not src_path.exists():
        print(f"Source DB not found: {src_path}")
        return

    src = sqlite3.connect(f"file:{src_path}?mode=ro", uri=True, timeout=5.0)
    dst = get_connection()
    dcur = dst.cursor()

    # 1. Migrate channels (preserve IDs so historical logs match)
    ch_rows = src.execute(
        "SELECT id, name, type, key, models, status, priority, weight, created_time FROM channels"
    ).fetchall()
    ch_migrated = 0
    for cid, name, ctype, key, models, status, prio, weight, ctime in ch_rows:
        rpm, rpd = _DEFAULT_LIMITS.get(ctype, (30, 1000))
        dcur.execute(
            """INSERT OR REPLACE INTO channels
               (id, name, type, key, models, status, priority, weight, rpm_limit, rpd_limit, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (cid, name or f"Channel #{cid}", ctype, key, models or "", status, prio or 10, weight or 1, rpm, rpd, ctime or int(time.time())),
        )
        ch_migrated += 1

    # 2. Migrate historical logs (preserve IDs, idempotent)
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

    # 3. Migrate routing_log if present
    routing_src = src_path.parent / "mdd_routing.db"
    routing_migrated = 0
    if routing_src.exists() and dcur.execute("SELECT COUNT(*) FROM routing_log").fetchone()[0] == 0:
        rsrc = sqlite3.connect(f"file:{routing_src}?mode=ro", uri=True, timeout=5.0)
        r_rows = rsrc.execute(
            "SELECT ts, requested, resolved, reason, est_tokens, has_tools, arabic_ratio, decision_ms, outcome FROM routing_log"
        ).fetchall()
        dcur.executemany(
            """INSERT INTO routing_log
               (ts, requested, resolved, reason, est_tokens, has_tools, arabic_ratio, decision_ms, outcome)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            r_rows,
        )
        routing_migrated = len(r_rows)
        rsrc.close()

    dst.commit()
    dst.close()
    print(f"Migrated to {MDD_DB_PATH}: channels={ch_migrated}, logs={logs_migrated}, routing_log={routing_migrated}")


if __name__ == "__main__":
    migrate()
