"""
Standalone SQLite database layer for MDD AI Gateway (Foundation Schema).
Separates channel identity (`channels`), technical model specs (`models_catalog`),
per-(channel, model) limits with evidence (`channel_model_limits`),
persistent runtime quota state (`quota_runtime_state`), and discovery audits (`discovery_snapshots`).
"""

import hashlib
import json
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

from app.core import providers

_ROOT_DIR = Path(__file__).resolve().parent.parent.parent
DATA_DIR = _ROOT_DIR / "data"
MDD_DB_PATH = DATA_DIR / "mdd_gateway.db"
_SSOT_PATH = Path(__file__).resolve().parent / "data" / "ssot_catalog.json"

_wal_initialized_paths: set[str] = set()


def get_connection() -> sqlite3.Connection:
    db_path = Path(MDD_DB_PATH)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), check_same_thread=False, timeout=15.0)
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA busy_timeout=15000;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


@contextmanager
def db_connection():
    """Yields a SQLite connection and guarantees closure on exit or error."""
    conn = get_connection()
    try:
        yield conn
    finally:
        conn.close()


def _ensure_column(cur: sqlite3.Cursor, table: str, col: str, col_def: str) -> None:
    cols = {r[1] for r in cur.execute(f"PRAGMA table_info({table})").fetchall()}
    if col not in cols:
        cur.execute(f"ALTER TABLE {table} ADD COLUMN {col} {col_def}")


def _load_ssot_raw() -> dict:
    if _SSOT_PATH.exists():
        try:
            return json.loads(_SSOT_PATH.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"models": {}, "free_tier_profiles": {}}


def _key_fingerprint(key: str) -> str:
    clean = (key or "").strip()
    if not clean:
        return ""
    return hashlib.sha256(clean.encode("utf-8")).hexdigest()[:8]


def _seed_limits_for_channel(
    cur: sqlite3.Cursor,
    cid: int,
    ctype: int,
    legacy_models: list[str],
    ssot: dict,
    now_ts: int,
) -> None:
    profiles = ssot.get("free_tier_profiles", {})
    models_meta = ssot.get("models", {})
    prov = providers.get_provider(ctype)

    # For per_channel quota providers (e.g. OpenRouter), seed the channel-wide '*' quota row
    if prov and prov.quota_scope == "per_channel":
        pool_prof = profiles.get(f"{ctype}:*")
        if pool_prof:
            _upsert_limit_row(cur, cid, "*", pool_prof, now_ts)

    candidate_models: list[str] = list(dict.fromkeys(legacy_models))
    for mid, mspec in models_meta.items():
        if mspec.get("provider_type") == ctype and mid not in candidate_models:
            candidate_models.append(mid)

    for mid in candidate_models:
        prof = profiles.get(f"{ctype}:{mid}")
        if prof:
            _upsert_limit_row(cur, cid, mid, prof, now_ts)
        else:
            mspec = models_meta.get(mid, {})
            ent = "disabled" if mspec.get("is_alias") else "unverified"
            _upsert_limit_row(
                cur,
                cid,
                mid,
                {
                    "entitlement": ent,
                    "limit_source": "legacy_migration",
                    "evidence_note": "Migrated from legacy channels.models; awaiting verification",
                },
                now_ts,
            )


def _upsert_limit_row(cur: sqlite3.Cursor, cid: int, model_id: str, prof: dict, now_ts: int) -> None:
    cur.execute(
        """INSERT INTO channel_model_limits (
               channel_id, model_id, entitlement,
               rpm_limit, rpd_limit, tpm_limit, itpm_limit, otpm_limit, tpd_limit,
               max_output_cap, limit_source, evidence_note, verified_at
           ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(channel_id, model_id) DO UPDATE SET
               entitlement = CASE WHEN channel_model_limits.limit_source = 'manual' THEN channel_model_limits.entitlement ELSE excluded.entitlement END,
               rpm_limit = CASE WHEN channel_model_limits.limit_source = 'manual' THEN channel_model_limits.rpm_limit ELSE excluded.rpm_limit END,
               rpd_limit = CASE WHEN channel_model_limits.limit_source = 'manual' THEN channel_model_limits.rpd_limit ELSE excluded.rpd_limit END,
               tpm_limit = CASE WHEN channel_model_limits.limit_source = 'manual' THEN channel_model_limits.tpm_limit ELSE excluded.tpm_limit END,
               itpm_limit = CASE WHEN channel_model_limits.limit_source = 'manual' THEN channel_model_limits.itpm_limit ELSE excluded.itpm_limit END,
               otpm_limit = CASE WHEN channel_model_limits.limit_source = 'manual' THEN channel_model_limits.otpm_limit ELSE excluded.otpm_limit END,
               tpd_limit = CASE WHEN channel_model_limits.limit_source = 'manual' THEN channel_model_limits.tpd_limit ELSE excluded.tpd_limit END,
               max_output_cap = CASE WHEN channel_model_limits.limit_source = 'manual' THEN channel_model_limits.max_output_cap ELSE excluded.max_output_cap END,
               limit_source = CASE WHEN channel_model_limits.limit_source = 'manual' THEN 'manual' ELSE excluded.limit_source END,
               evidence_note = CASE WHEN channel_model_limits.limit_source = 'manual' THEN channel_model_limits.evidence_note ELSE excluded.evidence_note END,
               verified_at = excluded.verified_at""",
        (
            cid,
            model_id,
            prof.get("entitlement", "unverified"),
            prof.get("rpm_limit"),
            prof.get("rpd_limit"),
            prof.get("tpm_limit"),
            prof.get("itpm_limit"),
            prof.get("otpm_limit"),
            prof.get("tpd_limit"),
            prof.get("max_output_cap"),
            prof.get("limit_source", "default_tier"),
            prof.get("evidence_note", ""),
            now_ts,
        ),
    )


def _extract_owner_label(channel_name: str) -> str:
    """Extracts account owner hint from channel label like '[Gemini #01] user@gmail.com'."""
    name = (channel_name or "").strip()
    if "]" in name:
        tail = name.split("]", 1)[1].strip()
        if tail:
            return tail
    return name


def _create_channels_table_sql(table_name: str = "channels") -> str:
    return f"""
        CREATE TABLE IF NOT EXISTS {table_name} (
            id               INTEGER PRIMARY KEY AUTOINCREMENT,
            name             TEXT NOT NULL,
            type             INTEGER NOT NULL,
            key              TEXT NOT NULL,
            key_fingerprint  TEXT NOT NULL DEFAULT '',
            base_url         TEXT NOT NULL DEFAULT '',
            tier             TEXT NOT NULL DEFAULT 'free',
            account_group    TEXT NOT NULL DEFAULT '',
            owner_label      TEXT NOT NULL DEFAULT '',
            quota_scope      TEXT NOT NULL DEFAULT 'per_model',
            reset_timezone   TEXT NOT NULL DEFAULT 'UTC',
            status           INTEGER NOT NULL DEFAULT 1,
            priority         INTEGER NOT NULL DEFAULT 10,
            expires_at       TEXT,
            last_verified_at INTEGER,
            created_at       INTEGER NOT NULL
        )
    """


def init_db() -> None:
    """Initializes and migrates standalone foundation + telemetry tables."""
    db_key = str(Path(MDD_DB_PATH).resolve())
    conn = get_connection()
    if db_key not in _wal_initialized_paths:
        conn.execute("PRAGMA journal_mode=WAL;")
        _wal_initialized_paths.add(db_key)

    cur = conn.cursor()

    existing_tables = {
        r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    }

    legacy_channel_models: dict[int, tuple[int, list[str]]] = {}
    needs_channel_rebuild = False

    if "channels" not in existing_tables:
        cur.execute(_create_channels_table_sql("channels"))
    else:
        ch_cols = {r[1] for r in cur.execute("PRAGMA table_info(channels)").fetchall()}
        if {"models", "rpm_limit", "rpd_limit", "weight"} & ch_cols:
            needs_channel_rebuild = True
            has_base_url = "base_url" in ch_cols
            has_models = "models" in ch_cols
            rows = cur.execute(
                f"""SELECT id, name, type, key,
                           {"COALESCE(base_url, '')" if has_base_url else "''"},
                           {"COALESCE(models, '')" if has_models else "''"},
                           status, priority, created_at
                    FROM channels ORDER BY id ASC"""
            ).fetchall()
            now_ts = int(time.time())
            cur.execute("PRAGMA foreign_keys=OFF;")
            cur.execute("DROP TABLE IF EXISTS channels_new")
            cur.execute(_create_channels_table_sql("channels_new"))
            for cid, name, ctype, key, base_url, models_str, status, prio, created_at in rows:
                prov = providers.get_provider(ctype)
                fp = _key_fingerprint(key)
                slug = prov.slug if prov else f"provider_{ctype}"
                q_scope = prov.quota_scope if prov else "per_model"
                r_tz = prov.reset_timezone if prov else "UTC"
                acct_group = f"{slug}_ch{cid}_{fp}"
                cur.execute(
                    """INSERT INTO channels_new (
                           id, name, type, key, key_fingerprint, base_url,
                           tier, account_group, owner_label, quota_scope, reset_timezone,
                           status, priority, expires_at, last_verified_at, created_at
                       ) VALUES (?, ?, ?, ?, ?, ?, 'free', ?, ?, ?, ?, ?, ?, NULL, NULL, ?)""",
                    (
                        cid,
                        name,
                        ctype,
                        (key or "").strip(),
                        fp,
                        (base_url or "").strip(),
                        acct_group,
                        _extract_owner_label(name),
                        q_scope,
                        r_tz,
                        status,
                        prio,
                        created_at or now_ts,
                    ),
                )
                legacy_channel_models[cid] = (
                    ctype,
                    [m.strip() for m in (models_str or "").split(",") if m.strip()],
                )
            cur.execute("DROP TABLE channels")
            cur.execute("ALTER TABLE channels_new RENAME TO channels")
            cur.execute("PRAGMA foreign_keys=ON;")
        else:
            _ensure_column(cur, "channels", "owner_label", "TEXT NOT NULL DEFAULT ''")
            for cid_o, cname_o in cur.execute("SELECT id, name FROM channels WHERE owner_label = ''").fetchall():
                cur.execute("UPDATE channels SET owner_label = ? WHERE id = ?", (_extract_owner_label(cname_o), cid_o))

    cur.execute("""
        CREATE TABLE IF NOT EXISTS models_catalog (
            model_id             TEXT PRIMARY KEY,
            provider_type        INTEGER NOT NULL,
            display_name         TEXT NOT NULL,
            owned_by             TEXT NOT NULL DEFAULT '--',
            family               TEXT NOT NULL DEFAULT '--',
            endpoint_kind        TEXT NOT NULL DEFAULT 'chat',
            modality             TEXT NOT NULL DEFAULT 'text -> text',
            context_window       INTEGER NOT NULL DEFAULT 0,
            max_output_tokens    INTEGER NOT NULL DEFAULT 0,
            supports_tools       INTEGER NOT NULL DEFAULT 0,
            supports_vision      INTEGER NOT NULL DEFAULT 0,
            supports_reasoning   INTEGER NOT NULL DEFAULT 0,
            supports_json        INTEGER NOT NULL DEFAULT 0,
            is_alias             INTEGER NOT NULL DEFAULT 0,
            canonical_model_id   TEXT,
            open_weights         INTEGER NOT NULL DEFAULT 0,
            release_date         TEXT NOT NULL DEFAULT 'N/A',
            status               TEXT NOT NULL DEFAULT 'active',
            input_price_per_1m   REAL NOT NULL DEFAULT 0.0,
            output_price_per_1m  REAL NOT NULL DEFAULT 0.0,
            supported_methods    TEXT NOT NULL DEFAULT '[]',
            provider_constraints TEXT NOT NULL DEFAULT '',
            spec_source          TEXT NOT NULL DEFAULT 'ssot_catalog',
            updated_at           INTEGER NOT NULL
        )
    """)
    for col_name, col_def in (
        ("family", "TEXT NOT NULL DEFAULT '--'"),
        ("modality", "TEXT NOT NULL DEFAULT 'text -> text'"),
        ("open_weights", "INTEGER NOT NULL DEFAULT 0"),
        ("release_date", "TEXT NOT NULL DEFAULT 'N/A'"),
        ("input_price_per_1m", "REAL NOT NULL DEFAULT 0.0"),
        ("output_price_per_1m", "REAL NOT NULL DEFAULT 0.0"),
        ("supported_methods", "TEXT NOT NULL DEFAULT '[]'"),
        ("provider_constraints", "TEXT NOT NULL DEFAULT ''"),
    ):
        _ensure_column(cur, "models_catalog", col_name, col_def)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS channel_model_limits (
            channel_id     INTEGER NOT NULL,
            model_id       TEXT NOT NULL,
            entitlement    TEXT NOT NULL DEFAULT 'unverified',
            rpm_limit      INTEGER,
            rpd_limit      INTEGER,
            tpm_limit      INTEGER,
            itpm_limit     INTEGER,
            otpm_limit     INTEGER,
            tpd_limit      INTEGER,
            max_output_cap INTEGER,
            limit_source   TEXT NOT NULL DEFAULT 'default_tier',
            evidence_note  TEXT NOT NULL DEFAULT '',
            verified_at    INTEGER NOT NULL,
            PRIMARY KEY (channel_id, model_id),
            FOREIGN KEY (channel_id) REFERENCES channels(id) ON DELETE CASCADE
        )
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_cml_model_ent ON channel_model_limits(model_id, entitlement)")

    cur.execute("""
        CREATE TABLE IF NOT EXISTS quota_runtime_state (
            channel_id           INTEGER NOT NULL,
            model_id             TEXT NOT NULL,
            state                TEXT NOT NULL DEFAULT 'OK',
            blocked_until        INTEGER,
            remaining_rpm        INTEGER,
            remaining_rpd        INTEGER,
            remaining_tpm        INTEGER,
            remaining_tpd        INTEGER,
            consecutive_failures INTEGER NOT NULL DEFAULT 0,
            last_header_ts       INTEGER,
            provider_reset_at    TEXT,
            last_error_class     TEXT,
            last_reason          TEXT NOT NULL DEFAULT '',
            updated_at           INTEGER NOT NULL,
            PRIMARY KEY (channel_id, model_id),
            FOREIGN KEY (channel_id) REFERENCES channels(id) ON DELETE CASCADE
        )
    """)
    for col_name, col_def in (
        ("remaining_tpd", "INTEGER"),
        ("consecutive_failures", "INTEGER NOT NULL DEFAULT 0"),
        ("last_header_ts", "INTEGER"),
    ):
        _ensure_column(cur, "quota_runtime_state", col_name, col_def)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS discovery_snapshots (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            channel_id   INTEGER NOT NULL,
            probe_kind   TEXT NOT NULL,
            status_code  INTEGER NOT NULL,
            summary_json TEXT NOT NULL,
            created_at   INTEGER NOT NULL,
            FOREIGN KEY (channel_id) REFERENCES channels(id) ON DELETE CASCADE
        )
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_disc_ch_created ON discovery_snapshots(channel_id, created_at)")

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
            created_at        INTEGER NOT NULL,
            request_id        TEXT NOT NULL DEFAULT '',
            requested_model   TEXT NOT NULL DEFAULT '',
            token_id          INTEGER,
            ttft_ms           REAL,
            status_code       INTEGER NOT NULL DEFAULT 200,
            cache_hit         INTEGER NOT NULL DEFAULT 0,
            usage_estimated   INTEGER NOT NULL DEFAULT 0,
            outcome           TEXT NOT NULL DEFAULT 'ok'
        )
    """)
    for col_name, col_def in (
        ("token_name", "TEXT NOT NULL DEFAULT ''"),
        ("request_id", "TEXT NOT NULL DEFAULT ''"),
        ("requested_model", "TEXT NOT NULL DEFAULT ''"),
        ("token_id", "INTEGER"),
        ("ttft_ms", "REAL"),
        ("status_code", "INTEGER NOT NULL DEFAULT 200"),
        ("cache_hit", "INTEGER NOT NULL DEFAULT 0"),
        ("usage_estimated", "INTEGER NOT NULL DEFAULT 0"),
        ("outcome", "TEXT NOT NULL DEFAULT 'ok'"),
    ):
        _ensure_column(cur, "logs", col_name, col_def)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_logs_created ON logs(created_at)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_logs_channel ON logs(channel_id, created_at)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_logs_model ON logs(model_name, created_at)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_logs_req_id ON logs(request_id)")

    cur.execute("""
        CREATE TABLE IF NOT EXISTS error_logs (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            channel_id   INTEGER,
            channel_name TEXT,
            model_name   TEXT,
            status_code  INTEGER NOT NULL,
            message      TEXT NOT NULL,
            created_at   INTEGER NOT NULL,
            request_id   TEXT NOT NULL DEFAULT '',
            error_class  TEXT NOT NULL DEFAULT '',
            is_terminal  INTEGER NOT NULL DEFAULT 0,
            stage        TEXT NOT NULL DEFAULT '',
            duration_ms  REAL NOT NULL DEFAULT 0.0
        )
    """)
    for col_name, col_def in (
        ("request_id", "TEXT NOT NULL DEFAULT ''"),
        ("error_class", "TEXT NOT NULL DEFAULT ''"),
        ("is_terminal", "INTEGER NOT NULL DEFAULT 0"),
        ("stage", "TEXT NOT NULL DEFAULT ''"),
        ("duration_ms", "REAL NOT NULL DEFAULT 0.0"),
    ):
        _ensure_column(cur, "error_logs", col_name, col_def)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_err_created ON error_logs(created_at)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_err_ch_created ON error_logs(channel_id, created_at)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_err_status ON error_logs(status_code, created_at)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_err_req_id ON error_logs(request_id)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_err_terminal_created ON error_logs(is_terminal, created_at)")

    cur.execute("""
        CREATE TABLE IF NOT EXISTS request_attempts (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            request_id   TEXT NOT NULL,
            attempt_no   INTEGER NOT NULL DEFAULT 1,
            stage        TEXT NOT NULL DEFAULT '',
            model_name   TEXT NOT NULL DEFAULT '',
            channel_id   INTEGER,
            channel_name TEXT NOT NULL DEFAULT '',
            status_code  INTEGER NOT NULL DEFAULT 0,
            error_class  TEXT NOT NULL DEFAULT '',
            outcome      TEXT NOT NULL DEFAULT '',
            ttft_ms      REAL,
            duration_ms  REAL NOT NULL DEFAULT 0.0,
            created_at   INTEGER NOT NULL
        )
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_attempts_req_id ON request_attempts(request_id)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_attempts_created ON request_attempts(created_at)")

    cur.execute("""
        CREATE TABLE IF NOT EXISTS routing_log (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            ts            INTEGER NOT NULL,
            requested     TEXT NOT NULL,
            resolved      TEXT NOT NULL,
            reason        TEXT NOT NULL,
            est_tokens    INTEGER,
            has_tools     INTEGER,
            arabic_ratio  REAL,
            decision_ms   REAL,
            outcome       TEXT DEFAULT 'pending',
            request_id    TEXT NOT NULL DEFAULT '',
            failover_used INTEGER NOT NULL DEFAULT 0,
            final_model   TEXT NOT NULL DEFAULT ''
        )
    """)
    for col_name, col_def in (
        ("request_id", "TEXT NOT NULL DEFAULT ''"),
        ("failover_used", "INTEGER NOT NULL DEFAULT 0"),
        ("final_model", "TEXT NOT NULL DEFAULT ''"),
    ):
        _ensure_column(cur, "routing_log", col_name, col_def)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_routing_ts ON routing_log(ts)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_routing_req_id ON routing_log(request_id)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_routing_outcome_ts ON routing_log(outcome, ts)")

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

    if needs_channel_rebuild and legacy_channel_models:
        ssot = _load_ssot_raw()
        now_ts = int(time.time())
        for mid, mspec in ssot.get("models", {}).items():
            cur.execute(
                """INSERT OR IGNORE INTO models_catalog (
                       model_id, provider_type, display_name, owned_by, endpoint_kind,
                       context_window, max_output_tokens, supports_tools, supports_vision,
                       supports_reasoning, supports_json, is_alias, canonical_model_id,
                       status, spec_source, updated_at
                   ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    mid,
                    int(mspec.get("provider_type", 0)),
                    mspec.get("display_name") or mid,
                    mspec.get("owned_by") or "--",
                    mspec.get("endpoint_kind") or "chat",
                    int(mspec.get("context_window") or 0),
                    int(mspec.get("max_output_tokens") or 0),
                    1 if mspec.get("supports_tools") else 0,
                    1 if mspec.get("supports_vision") else 0,
                    1 if mspec.get("supports_reasoning") else 0,
                    1 if mspec.get("supports_json") else 0,
                    1 if mspec.get("is_alias") else 0,
                    mspec.get("canonical_model_id"),
                    mspec.get("status") or "active",
                    mspec.get("spec_source") or "ssot_catalog",
                    now_ts,
                ),
            )
        for cid, (ctype, leg_models) in legacy_channel_models.items():
            _seed_limits_for_channel(cur, cid, ctype, leg_models, ssot, now_ts)

    conn.commit()
    conn.close()
