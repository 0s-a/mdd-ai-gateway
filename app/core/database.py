"""
Standalone SQLite database layer for MDD AI Gateway (v3).
Uses WAL mode for high-concurrency async/sync reads and writes.
"""

import sqlite3
from pathlib import Path

_ROOT_DIR = Path(__file__).resolve().parent.parent.parent
DATA_DIR = _ROOT_DIR / "data"
MDD_DB_PATH = DATA_DIR / "mdd_gateway.db"


def get_connection() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(MDD_DB_PATH), check_same_thread=False, timeout=5.0)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA busy_timeout=5000;")
    return conn


def _ensure_column(cur: sqlite3.Cursor, table: str, col: str, col_def: str) -> None:
    cols = {r[1] for r in cur.execute(f"PRAGMA table_info({table})").fetchall()}
    if col not in cols:
        cur.execute(f"ALTER TABLE {table} ADD COLUMN {col} {col_def}")


def init_db() -> None:
    """Initializes and upgrades standalone tables safely."""
    conn = get_connection()
    cur = conn.cursor()

    cur.execute("""
        CREATE TABLE IF NOT EXISTS channels (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            name       TEXT NOT NULL,
            type       INTEGER NOT NULL,
            key        TEXT NOT NULL,
            base_url   TEXT NOT NULL DEFAULT '',
            models     TEXT NOT NULL DEFAULT '',
            status     INTEGER NOT NULL DEFAULT 1,
            priority   INTEGER NOT NULL DEFAULT 10,
            weight     INTEGER NOT NULL DEFAULT 1,
            rpm_limit  INTEGER NOT NULL DEFAULT 30,
            rpd_limit  INTEGER NOT NULL DEFAULT 1500,
            created_at INTEGER NOT NULL
        )
    """)
    _ensure_column(cur, "channels", "base_url", "TEXT NOT NULL DEFAULT ''")

    cur.execute("""
        CREATE TABLE IF NOT EXISTS logs (
            id                INTEGER PRIMARY KEY AUTOINCREMENT,
            model_name        TEXT NOT NULL,
            channel_id        INTEGER,
            channel_name      TEXT,
            token_name        TEXT NOT NULL DEFAULT '',
            prompt_tokens     INTEGER NOT NULL DEFAULT 0,
            completion_tokens INTEGER NOT NULL DEFAULT 0,
            use_time          REAL NOT NULL DEFAULT 0.0,
            is_stream         INTEGER NOT NULL DEFAULT 0,
            created_at        INTEGER NOT NULL
        )
    """)
    _ensure_column(cur, "logs", "token_name", "TEXT NOT NULL DEFAULT ''")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_logs_created ON logs(created_at)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_logs_channel ON logs(channel_id, created_at)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_logs_model ON logs(model_name, created_at)")

    cur.execute("""
        CREATE TABLE IF NOT EXISTS error_logs (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            channel_id   INTEGER,
            channel_name TEXT,
            model_name   TEXT,
            status_code  INTEGER NOT NULL,
            message      TEXT NOT NULL,
            created_at   INTEGER NOT NULL
        )
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_err_created ON error_logs(created_at)")

    cur.execute("""
        CREATE TABLE IF NOT EXISTS routing_log (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            ts           INTEGER NOT NULL,
            requested    TEXT NOT NULL,
            resolved     TEXT NOT NULL,
            reason       TEXT NOT NULL,
            est_tokens   INTEGER,
            has_tools    INTEGER,
            arabic_ratio REAL,
            decision_ms  REAL,
            outcome      TEXT DEFAULT 'pending'
        )
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_routing_ts ON routing_log(ts)")

    cur.execute("""
        CREATE TABLE IF NOT EXISTS api_tokens (
            id             INTEGER PRIMARY KEY AUTOINCREMENT,
            name           TEXT NOT NULL,
            key            TEXT NOT NULL UNIQUE,
            status         INTEGER NOT NULL DEFAULT 1,
            allowed_models TEXT NOT NULL DEFAULT '',
            used_requests  INTEGER NOT NULL DEFAULT 0,
            used_tokens    INTEGER NOT NULL DEFAULT 0,
            created_at     INTEGER NOT NULL
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS settings (
            key        TEXT PRIMARY KEY,
            value      TEXT NOT NULL,
            updated_at INTEGER NOT NULL
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS thought_signatures (
            tool_call_id TEXT PRIMARY KEY,
            signature    TEXT NOT NULL,
            created_at   INTEGER NOT NULL
        )
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_tsig_created ON thought_signatures(created_at)")

    conn.commit()
    conn.close()
