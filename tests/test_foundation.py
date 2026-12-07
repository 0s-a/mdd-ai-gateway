import sqlite3
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import httpx

from app.core import database, discovery, key_rotator, providers, registry, sanitizer
from app.main import app


class TestProvidersAndSanitizer(unittest.TestCase):
    def test_01_reset_window_dst_aware(self):
        # Winter PST (UTC-8): 2026-12-07 09:00 UTC == 01:00 PST -> cycle started at 08:00 UTC
        winter = datetime(2026, 12, 7, 9, 0, tzinfo=timezone.utc)
        c_start, c_next, hhmm = providers.get_reset_window("America/Los_Angeles", now_utc=winter)
        self.assertEqual(datetime.fromtimestamp(c_start, tz=timezone.utc).hour, 8)
        self.assertEqual(datetime.fromtimestamp(c_next, tz=timezone.utc).hour, 8)
        self.assertEqual(hhmm, "23:00")

        # Summer PDT (UTC-7): 2026-07-15 07:30 UTC == 00:30 PDT -> cycle started at 07:00 UTC
        summer = datetime(2026, 7, 15, 7, 30, tzinfo=timezone.utc)
        c_start_s, _, hhmm_s = providers.get_reset_window("America/Los_Angeles", now_utc=summer)
        self.assertEqual(datetime.fromtimestamp(c_start_s, tz=timezone.utc).hour, 7)
        self.assertEqual(hhmm_s, "23:30")

    def test_02_parse_groq_rate_limit_headers(self):
        hdrs = {
            "x-ratelimit-limit-requests": "1000",
            "x-ratelimit-remaining-requests": "999",
            "x-ratelimit-limit-tokens": "8000",
            "x-ratelimit-remaining-tokens": "7986",
            "x-ratelimit-reset-requests": "1m26.4s",
            "x-ratelimit-reset-tokens": "547ms",
        }
        parsed = providers.parse_rate_limit_headers(1, hdrs)
        self.assertEqual(parsed["rpd_limit"], 1000)
        self.assertEqual(parsed["remaining_rpd"], 999)
        self.assertEqual(parsed["tpm_limit"], 8000)
        self.assertEqual(parsed["remaining_tpm"], 7986)
        self.assertEqual(parsed["reset_requests_sec"], 86.4)
        self.assertEqual(parsed["reset_tokens_sec"], 0.547)

    def test_03_classify_upstream_errors(self):
        gem_20 = (
            '[{"error":{"code":429,"message":"Quota exceeded for metric: '
            'generativelanguage.googleapis.com/generate_content_free_tier_requests, '
            'limit: 20, model: gemini-3.5-flash, description: Generate content requests per day"}}]'
        )
        c1 = providers.classify_upstream_error(24, 429, gem_20)
        self.assertEqual(c1["error_class"], "DAILY_EXHAUSTED")
        self.assertEqual(c1["metric"], "rpd")
        self.assertEqual(c1["limit_value"], 20)

        gem_0 = (
            '[{"error":{"code":429,"message":"Quota exceeded for metric: '
            'generativelanguage.googleapis.com/generate_content_free_tier_requests, '
            'limit: 0, model: gemini-4-neon"}}]'
        )
        c2 = providers.classify_upstream_error(24, 429, gem_0)
        self.assertEqual(c2["error_class"], "QUOTA_ZERO")
        self.assertEqual(c2["limit_value"], 0)

        groq_otpm = (
            '{"error":{"message":"Request too large for model `qwen/qwen3.8-27b` '
            'on output tokens per minute (OTPM): Limit 1000, Requested 1618."}}'
        )
        c3 = providers.classify_upstream_error(1, 429, groq_otpm)
        self.assertEqual(c3["error_class"], "PAYLOAD_TOO_LARGE")
        self.assertEqual(c3["metric"], "otpm")
        self.assertEqual(c3["limit_value"], 1000)

        groq_itpm = (
            '{"error":{"message":"Request too large for model `qwen/qwen3.8-27b` '
            'on input tokens per minute (ITPM): Limit 7000, Requested 11496."}}'
        )
        c4 = providers.classify_upstream_error(1, 413, groq_itpm)
        self.assertEqual(c4["error_class"], "PAYLOAD_TOO_LARGE")
        self.assertEqual(c4["metric"], "itpm")
        self.assertEqual(c4["limit_value"], 7000)

        or_pool = '{"error":{"code":429,"metadata":{"raw":"model is temporarily rate-limited upstream","limit_source":"upstream_provider_shared_pool"}}}'
        self.assertEqual(providers.classify_upstream_error(20, 429, or_pool)["error_class"], "UPSTREAM_CONGESTION")

        or_daily = '{"error":{"message":"Rate limit exceeded: free-models-per-day"}}'
        self.assertEqual(providers.classify_upstream_error(20, 429, or_daily)["error_class"], "DAILY_EXHAUSTED")

        dep = '{"error":{"code":404,"message":"This model is no longer available to new users"}}'
        self.assertEqual(providers.classify_upstream_error(24, 404, dep)["error_class"], "DEPRECATED_MODEL")

        req_tools = '{"error":{"code":400,"message":"The toolcall model requires a non-empty \'tools\' array"}}'
        self.assertEqual(providers.classify_upstream_error(20, 400, req_tools)["error_class"], "REQUIRES_TOOLS")

    def test_04_sanitizer_redacts_all_provider_key_formats(self):
        payload = {
            "messages": [
                {
                    "role": "user",
                    "content": (
                        "gem=AQ.Ab8RN6KfJ1234567890abcdefABCDEF1234567890abcd "
                        "old=AIzaSyA1234567890abcdefABCDEF1234567890 "
                        "groq=gsk_aZ1234567890abcdefABCDEF1234567890abcd "
                        "or=sk-or-v1-1234567890abcdefABCDEF1234567890abcdef"
                    ),
                }
            ]
        }
        with patch.object(sanitizer.settings_store, "get_setting", return_value=True):
            cleaned = sanitizer.sanitize_chat_payload(payload)
        txt = cleaned["messages"][0]["content"]
        self.assertNotIn("AQ.Ab8", txt)
        self.assertNotIn("AIzaSy", txt)
        self.assertNotIn("gsk_aZ", txt)
        self.assertNotIn("sk-or-v1", txt)
        self.assertEqual(txt.count("[REDACTED_SECRET]"), 4)


class TestFoundationMigrationAndAPI(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self._db_path = Path(self._tmpdir.name) / "test_foundation.db"
        self._orig_db_path = database.MDD_DB_PATH
        database.MDD_DB_PATH = self._db_path
        database._wal_initialized_paths.clear()
        key_rotator.invalidate_cache()

        # Build a legacy schema DB simulating pre-foundation state
        conn = sqlite3.connect(str(self._db_path))
        conn.execute("""
            CREATE TABLE channels (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                type INTEGER NOT NULL,
                key TEXT NOT NULL,
                base_url TEXT NOT NULL DEFAULT '',
                models TEXT NOT NULL DEFAULT '',
                status INTEGER NOT NULL DEFAULT 1,
                priority INTEGER NOT NULL DEFAULT 10,
                weight INTEGER NOT NULL DEFAULT 1,
                rpm_limit INTEGER NOT NULL DEFAULT 30,
                rpd_limit INTEGER NOT NULL DEFAULT 1500,
                created_at INTEGER NOT NULL
            )
        """)
        conn.execute(
            "INSERT INTO channels (id, name, type, key, models, status, priority, rpm_limit, rpd_limit, created_at) "
            "VALUES (1, '[OpenRouter #01]', 20, 'sk-or-v1-test1234567890', 'nvidia/nemotron-3.5-lightning:free', 1, 5, 20, 50, 1700000000)"
        )
        conn.execute(
            "INSERT INTO channels (id, name, type, key, models, status, priority, rpm_limit, rpd_limit, created_at) "
            "VALUES (2, '[Groq #01]', 1, 'gsk_test1234567890', 'qwen/qwen3.8-27b,allam-2-7b,whisper-large-v3', 1, 10, 30, 14400, 1700000000)"
        )
        conn.execute(
            "INSERT INTO channels (id, name, type, key, models, status, priority, rpm_limit, rpd_limit, created_at) "
            "VALUES (3, '[Gemini #01]', 24, 'AQ.Ab8test1234567890abcdef1234567890', 'gemini-3.5-flash,gemini-3.5-flash-lite', 1, 10, 15, 1500, 1700000000)"
        )
        conn.execute("""
            CREATE TABLE logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                model_name TEXT NOT NULL,
                channel_id INTEGER,
                channel_name TEXT,
                token_name TEXT NOT NULL DEFAULT '',
                prompt_tokens INTEGER NOT NULL DEFAULT 0,
                completion_tokens INTEGER NOT NULL DEFAULT 0,
                use_time REAL NOT NULL DEFAULT 0.0,
                is_stream INTEGER NOT NULL DEFAULT 0,
                created_at INTEGER NOT NULL
            )
        """)
        conn.execute("INSERT INTO logs (model_name, channel_id, channel_name, created_at) VALUES ('qwen/qwen3.8-27b', 2, '[Groq #01]', 1700000010)")
        conn.commit()
        conn.close()

    def tearDown(self):
        database.MDD_DB_PATH = self._orig_db_path
        database._wal_initialized_paths.clear()
        key_rotator.invalidate_cache()
        self._tmpdir.cleanup()

    def test_05_legacy_migration_specs_vs_limits_and_manual_precedence(self):
        database.init_db()

        conn = database.get_connection()
        ch_cols = {r[1] for r in conn.execute("PRAGMA table_info(channels)").fetchall()}
        self.assertFalse({"models", "rpm_limit", "rpd_limit", "weight"} & ch_cols)
        self.assertTrue({"key_fingerprint", "account_group", "quota_scope", "reset_timezone", "tier"} <= ch_cols)

        # Historical logs preserved
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM logs").fetchone()[0], 1)

        # Technical spec vs free-tier limit separation for qwen/qwen3.8-27b
        spec = conn.execute(
            "SELECT context_window, max_output_tokens, endpoint_kind FROM models_catalog WHERE model_id='qwen/qwen3.8-27b'"
        ).fetchone()
        self.assertEqual(spec, (131072, 16384, "chat"))

        lim = conn.execute(
            "SELECT rpd_limit, tpm_limit, itpm_limit, otpm_limit, max_output_cap, limit_source "
            "FROM channel_model_limits WHERE channel_id=2 AND model_id='qwen/qwen3.8-27b'"
        ).fetchone()
        self.assertEqual(lim, (1000, 8000, 7000, 1000, 950, "live_header"))

        # OpenRouter channel-wide '*' pool row exists
        or_pool = conn.execute(
            "SELECT rpd_limit, rpm_limit FROM channel_model_limits WHERE channel_id=1 AND model_id='*'"
        ).fetchone()
        self.assertEqual(or_pool, (50, 20))

        # Gemini 3.5 Flash has learned 20 RPD while 4-hydrogen is verified
        gem_flash = conn.execute(
            "SELECT rpd_limit, limit_source FROM channel_model_limits WHERE channel_id=3 AND model_id='gemini-3.5-flash'"
        ).fetchone()
        self.assertEqual(gem_flash, (20, "error_learned"))

        gem_h2 = conn.execute(
            "SELECT entitlement FROM channel_model_limits WHERE channel_id=3 AND model_id='gemini-4-hydrogen'"
        ).fetchone()
        self.assertEqual(gem_h2, ("verified",))

        # Manual override must survive seed_foundation_from_ssot()
        conn.execute(
            "UPDATE channel_model_limits SET rpd_limit=777, limit_source='manual' WHERE channel_id=3 AND model_id='gemini-3.5-flash'"
        )
        conn.commit()
        conn.close()

        discovery.seed_foundation_from_ssot()
        conn2 = database.get_connection()
        after_manual = conn2.execute(
            "SELECT rpd_limit, limit_source FROM channel_model_limits WHERE channel_id=3 AND model_id='gemini-3.5-flash'"
        ).fetchone()
        conn2.close()
        self.assertEqual(after_manual, (777, "manual"))

        # key_rotator only exposes verified chat non-alias models (excludes whisper, quota_zero, deprecated, aliases)
        active_ids = set(key_rotator.list_active_model_ids())
        self.assertIn("gemini-4-hydrogen", active_ids)
        self.assertIn("qwen/qwen3.8-27b", active_ids)
        self.assertNotIn("whisper-large-v3", active_ids)
        self.assertNotIn("gemini-4-neon", active_ids)
        self.assertNotIn("gemini-2.5-flash", active_ids)
        self.assertNotIn("gemini-flash-latest", active_ids)

    async def test_06_foundation_inventory_and_status_endpoints(self):
        database.init_db()
        app.state.http_client = httpx.AsyncClient()
        try:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                r_inv = await client.get("/api/foundation/inventory")
                self.assertEqual(r_inv.status_code, 200)
                inv = r_inv.json()
                self.assertEqual(len(inv["channels"]), 3)
                # Ensure raw keys are NEVER leaked in inventory
                serialized = str(inv)
                self.assertNotIn("sk-or-v1-test1234567890", serialized)
                self.assertNotIn("gsk_test1234567890", serialized)
                self.assertNotIn("AQ.Ab8test1234567890", serialized)

                r_models = await client.get("/v1/models")
                self.assertEqual(r_models.status_code, 200)
                ids = {m["id"] for m in r_models.json()["data"]}
                self.assertIn("gemini-4-hydrogen", ids)
                self.assertIn("mdd-auto", ids)

                r_status = await client.get("/api/status")
                self.assertEqual(r_status.status_code, 200)
                st = r_status.json()
                self.assertIn("Google Gemini", st["providers"])
                self.assertIn("Groq Cloud", st["providers"])
                self.assertIn("OpenRouter", st["providers"])
        finally:
            await app.state.http_client.aclose()

    async def test_07_extended_models_catalog_tiers_and_detail(self):
        database.init_db()
        spec = registry.get_model("qwen/qwen3.8-27b")
        self.assertIsNotNone(spec)
        self.assertEqual(spec["max_output"], 16384)
        self.assertEqual(spec["family"], "qwen")
        self.assertTrue(spec["open_weights"])
        self.assertIn("tools", spec["capabilities"])
        self.assertTrue(spec["provider_constraints"])
        self.assertIsInstance(spec["supported_methods"], list)

        app.state.http_client = httpx.AsyncClient()
        try:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                r_status = await client.get("/api/status")
                self.assertEqual(r_status.status_code, 200)
                tiers_by_id = {m["id"]: m["tier"] for m in r_status.json()["telemetry"]["models_catalog"]}
                self.assertEqual(tiers_by_id.get("gemini-4-hydrogen"), "S")
                self.assertEqual(tiers_by_id.get("allam-2-7b"), "A")
                self.assertEqual(tiers_by_id.get("gemini-3.5-transcribe"), "Audio")

                r_det = await client.get("/api/model/gemini-4-hydrogen")
                self.assertEqual(r_det.status_code, 200)
                det = r_det.json()
                self.assertEqual(det["tier"], "S")
                self.assertEqual(det["metadata"]["max_output"], 65536)
                self.assertEqual(det["metadata"]["family"], "gemini")
                self.assertIn("tools", det["metadata"]["capabilities"])
        finally:
            await app.state.http_client.aclose()

    async def test_08_channel_crud_syncs_owner_label_and_models_override(self):
        database.init_db()
        app.state.http_client = httpx.AsyncClient()
        try:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                r_create = await client.post(
                    "/api/channels",
                    json={
                        "name": "[Gemini #99] alice@example.com",
                        "type": 24,
                        "key": "AQ.Ab8_create_test_key",
                        "tier": "free",
                        "account_group": "custom_gem_99",
                        "models": "gemini-4-hydrogen,gemini-3.5-flash-lite",
                        "priority": 15,
                    },
                )
                self.assertEqual(r_create.status_code, 200)
                new_id = r_create.json()["id"]

                conn = database.get_connection()
                ch_row = conn.execute(
                    "SELECT owner_label, tier, account_group FROM channels WHERE id = ?",
                    (new_id,),
                ).fetchone()
                lim_rows = {
                    r[0]: r[1]
                    for r in conn.execute(
                        "SELECT model_id, entitlement FROM channel_model_limits WHERE channel_id = ?",
                        (new_id,),
                    ).fetchall()
                }
                conn.close()
                self.assertEqual(ch_row, ("alice@example.com", "free", "custom_gem_99"))
                self.assertEqual(lim_rows.get("gemini-4-hydrogen"), "verified")
                self.assertEqual(lim_rows.get("gemini-3.5-flash-lite"), "verified")

                r_upd = await client.put(
                    f"/api/channels/{new_id}",
                    json={
                        "tier": "paid",
                        "owner_label": "alice-work@example.com",
                        "models": "gemini-3.6-flash",
                    },
                )
                self.assertEqual(r_upd.status_code, 200)
                conn2 = database.get_connection()
                upd_row = conn2.execute(
                    "SELECT owner_label, tier FROM channels WHERE id = ?",
                    (new_id,),
                ).fetchone()
                has_36 = conn2.execute(
                    "SELECT entitlement FROM channel_model_limits WHERE channel_id = ? AND model_id = 'gemini-3.6-flash'",
                    (new_id,),
                ).fetchone()
                conn2.close()
                self.assertEqual(upd_row, ("alice-work@example.com", "paid"))
                self.assertEqual(has_36, ("verified",))
        finally:
            await app.state.http_client.aclose()

    async def test_09_snapshot_pruning_and_openrouter_runtime_sync(self):
        database.init_db()
        conn = database.get_connection()
        for i in range(5):
            discovery._save_snapshot(conn, 1, "auth_key", 200, {"seq": i}, now_ts=1000 + i)
        conn.commit()
        kept = conn.execute(
            "SELECT COUNT(*), MIN(created_at), MAX(created_at) FROM discovery_snapshots WHERE channel_id = 1 AND probe_kind = 'auth_key'"
        ).fetchone()
        conn.close()
        self.assertEqual(kept, (3, 1002, 1004))

        class _FakeResp:
            def __init__(self, status_code: int, body: dict):
                self.status_code = status_code
                self._body = body
                self.text = ""

            def json(self):
                return self._body

        class _FakeClient:
            def __init__(self, rem: int):
                self.rem = rem

            async def get(self, url, headers=None, timeout=15.0):
                return _FakeResp(
                    200,
                    {
                        "data": {
                            "free_model_daily_requests": {
                                "limit": 50,
                                "used": 50 - self.rem,
                                "remaining": self.rem,
                            },
                            "is_free_tier": True,
                            "workspace_id": "ws-test",
                        }
                    },
                )

        ch = {"id": 1, "key": "sk-or-v1-test1234567890", "account_group": ""}
        await discovery._discover_openrouter_channel(_FakeClient(38), ch, {})
        conn2 = database.get_connection()
        rt_ok = conn2.execute(
            "SELECT state, blocked_until, remaining_rpd, remaining_rpm FROM quota_runtime_state WHERE channel_id = 1 AND model_id = '*'"
        ).fetchone()
        conn2.close()
        self.assertEqual(rt_ok, ("OK", None, 38, 20))

        await discovery._discover_openrouter_channel(_FakeClient(0), ch, {})
        conn3 = database.get_connection()
        rt_exh = conn3.execute(
            "SELECT state, blocked_until, remaining_rpd, remaining_rpm FROM quota_runtime_state WHERE channel_id = 1 AND model_id = '*'"
        ).fetchone()
        conn3.close()
        self.assertEqual(rt_exh[0], "EXHAUSTED_DAILY")
        self.assertIsNotNone(rt_exh[1])
        self.assertEqual(rt_exh[2:], (0, 0))


if __name__ == "__main__":
    unittest.main()
