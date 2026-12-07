import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import httpx

from app.core import (
    adaptive_engine,
    database,
    discovery,
    key_rotator,
    quota_tracker,
    settings_store,
    smart_router,
)
from app.main import app
from app.routers import v1


class TestUIContracts(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self._db_path = Path(self._tmpdir.name) / "ui_contracts_test.db"
        self._db_patch = patch.object(database, "MDD_DB_PATH", self._db_path)
        self._db_patch.start()
        database._wal_initialized_paths.clear()
        settings_store._CACHE = None
        key_rotator.invalidate_cache()
        quota_tracker.clear_memory_state()
        quota_tracker._hydrated_db_path = None
        adaptive_engine._aimd_by_channel.clear()
        adaptive_engine._aimd_by_cm.clear()
        adaptive_engine._arms.clear()
        smart_router._health_registry.clear()
        v1.clear_response_cache()

        database.init_db()
        now_ts = int(time.time())
        with database.db_connection() as conn:
            conn.executemany(
                """INSERT INTO channels (
                       id, name, type, key, key_fingerprint, base_url,
                       tier, account_group, owner_label, quota_scope, reset_timezone,
                       status, priority, created_at
                   ) VALUES (?, ?, ?, ?, ?, '', 'free', ?, ?, ?, ?, 1, 10, ?)""",
                [
                    (2, "[Groq #01] acct2", 1, "gsk-test-2", "gq222222", "gq1", "acct2", "per_model", "UTC", now_ts),
                    (3, "[Gemini #01] acct3", 24, "AIza-test-3", "gm333333", "gm1", "acct3", "per_model", "America/Los_Angeles", now_ts),
                ],
            )
            conn.commit()
        discovery.seed_foundation_from_ssot()
        with database.db_connection() as conn:
            for cid, mid, rpm, rpd in [
                (2, "openai/gpt-oss-20b", 30, 1000),
                (3, "gemini-3.5-flash-lite", 15, 20),
            ]:
                conn.execute(
                    """INSERT INTO channel_model_limits (
                           channel_id, model_id, entitlement, rpm_limit, rpd_limit, limit_source, verified_at
                       ) VALUES (?, ?, 'verified', ?, ?, 'ssot_profile', ?)
                       ON CONFLICT(channel_id, model_id) DO UPDATE SET
                           entitlement='verified',
                           rpm_limit=COALESCE(excluded.rpm_limit, channel_model_limits.rpm_limit),
                           rpd_limit=COALESCE(excluded.rpd_limit, channel_model_limits.rpd_limit)""",
                    (cid, mid, rpm, rpd, now_ts),
                )

            conn.executemany(
                """INSERT INTO logs (
                       model_name, channel_id, channel_name, token_name,
                       prompt_tokens, completion_tokens, use_time, is_stream,
                       created_at, request_id, requested_model, token_id,
                       ttft_ms, status_code, cache_hit, usage_estimated, outcome
                   ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                [
                    ("gemini-3.5-flash-lite", 3, "[Gemini #01] acct3", "TokA", 10, 20, 0.5, 0, now_ts - 20, "req-log-1", "gemini-3.5-flash-lite", 1, 120.0, 200, 0, 0, "ok"),
                    ("openai/gpt-oss-20b", 2, "[Groq #01] acct2", "TokB", 30, 40, 4.2, 1, now_ts - 10, "req-log-2", "mdd-auto", 1, 220.0, 200, 0, 0, "failover"),
                ],
            )
            conn.executemany(
                """INSERT INTO error_logs (
                       channel_id, channel_name, model_name, status_code,
                       message, created_at, request_id, error_class
                   ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                [
                    (3, "[Gemini #01] acct3", "gemini-3.5-flash-lite", 429, "Quota exceeded", now_ts - 15, "req-err-1", "rate_limit"),
                    (2, "[Groq #01] acct2", "openai/gpt-oss-20b", 503, "Upstream unavailable", now_ts - 5, "req-err-2", "server_error"),
                ],
            )
            conn.executemany(
                """INSERT INTO routing_log (
                       ts, requested, resolved, reason, est_tokens,
                       has_tools, arabic_ratio, decision_ms, outcome,
                       request_id, failover_used, final_model
                   ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                [
                    (now_ts - 18, "mdd-auto", "gemini-3.5-flash-lite", "fast_default", 120, 0, 0.0, 1.5, "direct", "req-rt-1", 0, "gemini-3.5-flash-lite"),
                    (now_ts - 8, "mdd-auto", "openai/gpt-oss-20b", "fallback_failed", 200, 1, 0.0, 3.2, "error", "req-rt-2", 0, "openai/gpt-oss-20b"),
                ],
            )
            conn.commit()

        key_rotator.invalidate_cache()
        quota_tracker.hydrate_from_db(force=True)
        self._prev_client = getattr(app.state, "http_client", None)
        app.state.http_client = MagicMock()

    def tearDown(self):
        app.state.http_client = self._prev_client
        v1.clear_response_cache()
        quota_tracker.clear_memory_state()
        adaptive_engine._aimd_by_channel.clear()
        adaptive_engine._aimd_by_cm.clear()
        adaptive_engine._arms.clear()
        smart_router._health_registry.clear()
        self._db_patch.stop()
        self._tmpdir.cleanup()

    async def test_01_logs_sorting_fallback_and_failover_filter(self):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            r_sorted = await client.get("/api/logs?sort=latency_sec&dir=desc")
            self.assertEqual(r_sorted.status_code, 200)
            data_sorted = r_sorted.json()
            self.assertEqual(data_sorted["sort"], "latency_sec")
            self.assertEqual(data_sorted["dir"], "desc")
            self.assertGreaterEqual(len(data_sorted["items"]), 2)
            self.assertEqual(data_sorted["items"][0]["latency_sec"], 4.2)
            self.assertEqual(data_sorted["items"][1]["latency_sec"], 0.5)

            r_bad_sort = await client.get("/api/logs?sort=nonexistent_col;DROP&dir=asc")
            self.assertEqual(r_bad_sort.status_code, 200)
            data_bad = r_bad_sort.json()
            self.assertEqual(data_bad["sort"], "id")
            self.assertEqual(data_bad["dir"], "asc")

            r_fo = await client.get("/api/logs?mode=failover")
            self.assertEqual(r_fo.status_code, 200)
            data_fo = r_fo.json()
            self.assertEqual(data_fo["total"], 1)
            self.assertEqual(data_fo["items"][0]["outcome"], "failover")

    async def test_02_errors_provider_filter_and_routing_logs_pagination(self):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            r_gem = await client.get("/api/errors?provider=gemini")
            self.assertEqual(r_gem.status_code, 200)
            d_gem = r_gem.json()
            self.assertEqual(d_gem["total"], 1)
            self.assertEqual(d_gem["items"][0]["status_code"], 429)

            r_groq = await client.get("/api/errors?provider=groq")
            self.assertEqual(r_groq.status_code, 200)
            d_groq = r_groq.json()
            self.assertEqual(d_groq["total"], 1)
            self.assertEqual(d_groq["items"][0]["status_code"], 503)

            r_rt = await client.get("/api/routing-logs?page=1&limit=10&outcome=error")
            self.assertEqual(r_rt.status_code, 200)
            d_rt = r_rt.json()
            self.assertEqual(d_rt["total"], 1)
            self.assertEqual(d_rt["pages"], 1)
            self.assertEqual(d_rt["summary"]["errors"], 1)
            self.assertEqual(d_rt["items"][0]["outcome"], "error")

    async def test_03_status_metadata_and_catalog_contracts(self):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            res = await client.get("/api/status")
            self.assertEqual(res.status_code, 200)
            payload = res.json()
            p_names = [p["display_name"] for p in payload.get("providers_meta", [])]
            self.assertIn("Google Gemini", p_names)
            self.assertIn("Groq Cloud", p_names)
            self.assertEqual(payload["window_meta"]["quota_cycle"], "provider_tz")

            catalog = payload["telemetry"]["models_catalog"]
            self.assertGreater(len(catalog), 0)
            for item in catalog:
                self.assertIn("circuit_state", item)
                self.assertIn("active_channels", item)
                self.assertIn("blocked_channels", item)
                self.assertIn("context_window", item)

    async def test_04_validation_400_and_all_page_routes_200(self):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            r_ch = await client.post("/api/channels", json={"name": "   ", "type": 24, "key": "AIza-test-9"})
            self.assertEqual(r_ch.status_code, 400)

            r_tok = await client.post("/api/tokens", json={"name": "  "})
            self.assertEqual(r_tok.status_code, 400)

            routes = [
                "/",
                "/overview",
                "/activity",
                "/providers",
                "/models",
                "/routing",
                "/analytics",
                "/playground",
                "/settings",
                "/channels",
                "/traffic",
                "/usage",
                "/tokens",
                "/monitor",
            ]
            for path in routes:
                r_page = await client.get(path)
                self.assertEqual(r_page.status_code, 200, f"Route {path} returned {r_page.status_code}")
