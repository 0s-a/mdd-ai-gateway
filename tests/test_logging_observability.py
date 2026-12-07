import io
import json
import logging
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import httpx

from app.core import (
    adaptive_engine,
    database,
    discovery,
    key_rotator,
    logging_setup,
    monitor_service,
    quota_tracker,
    settings_store,
    smart_router,
    telemetry_writer,
    upstream_client,
)
from app.main import app
from app.routers import v1


class _FakeStreamNoUsage:
    def __init__(self, chunks: list[bytes]):
        self.status_code = 200
        self.headers = {}
        self._chunks = chunks

    async def aread(self) -> bytes:
        return b""

    async def aclose(self) -> None:
        return None

    async def aiter_bytes(self):
        for c in self._chunks:
            yield c


class TestLoggingAndObservability(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self._db_path = Path(self._tmpdir.name) / "obs_test.db"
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
                    (1, "[OpenRouter #01] acct1", 20, "sk-or-test-1", "or111111", "or1", "acct1", "per_channel", "UTC", now_ts),
                    (2, "[Groq #01] acct2", 1, "gsk-test-2", "gq222222", "gq1", "acct2", "per_model", "UTC", now_ts),
                    (3, "[Gemini #01] acct3", 24, "AIza-test-3", "gm333333", "gm1", "acct3", "per_model", "America/Los_Angeles", now_ts),
                    (4, "[Gemini #02] acct4", 24, "AIza-test-4", "gm444444", "gm2", "acct4", "per_model", "America/Los_Angeles", now_ts),
                ],
            )
            conn.commit()
        discovery.seed_foundation_from_ssot()
        with database.db_connection() as conn:
            for cid, mid, rpm, rpd in [
                (1, "*", 20, 50),
                (1, "nvidia/nemotron-3.5-super-vl:free", 20, 50),
                (2, "openai/gpt-oss-20b", 30, 1000),
                (3, "gemini-3.5-flash-lite", 15, 20),
                (3, "gemini-4-hydrogen", 15, 100),
                (4, "gemini-3.5-flash-lite", 15, 20),
                (4, "gemini-4-hydrogen", 15, 100),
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

    def test_01_logging_setup_request_id_and_secret_redaction(self):
        logging_setup.configure_logging("INFO", force=True)
        root = logging.getLogger()
        struct_handler = next(h for h in root.handlers if getattr(h, "_mdd_structured", False))
        buf = io.StringIO()
        prev_stream = struct_handler.stream
        struct_handler.stream = buf
        tok = logging_setup.set_request_id("req-trace-99")
        try:
            logging.getLogger("obs.test").info(
                "Upstream failed with key=%s and %s and %s",
                "AIzaSyA1234567890abcdefABCDEF1234567890",
                "gsk_aZ1234567890abcdefABCDEF1234567890abcd",
                "sk-or-v1-1234567890abcdefABCDEF1234567890abcdef",
            )
        finally:
            logging_setup.reset_request_id(tok)
            struct_handler.stream = prev_stream

        line = buf.getvalue()
        self.assertIn("[obs.test]", line)
        self.assertIn("[req=req-trace-99]", line)
        self.assertNotIn("AIzaSy", line)
        self.assertNotIn("gsk_aZ", line)
        self.assertNotIn("sk-or-v1-", line)
        self.assertEqual(line.count("[REDACTED_SECRET]"), 3)

    def test_02_routing_log_preserves_failover_and_final_model(self):
        row_id = smart_router.log_routing_decision(
            requested="mdd-auto",
            resolved="gemini-4-hydrogen",
            reason="has_tools",
            est_tokens=120,
            has_tools=True,
            arabic_ratio=0.0,
            decision_ms=1.5,
            request_id="req-fo-1",
        )
        smart_router.update_routing_outcome(row_id, "failover", failover_used=True, final_model="gemini-3.5-flash-lite")
        # Subsequent success completion must NOT wipe out failover status!
        smart_router.update_routing_outcome(row_id, "success", failover_used=True, final_model="gemini-3.5-flash-lite")

        with database.db_connection() as conn:
            row = conn.execute(
                "SELECT outcome, failover_used, final_model, request_id FROM routing_log WHERE id = ?",
                (row_id,),
            ).fetchone()
        self.assertEqual(row, ("failover", 1, "gemini-3.5-flash-lite", "req-fo-1"))
        stats = smart_router.get_routing_stats()
        self.assertEqual(stats["failover_count_24h"], 1)

    async def test_03_stream_usage_injection_and_estimated_fallback(self):
        for ctype in (24, 1, 20):
            adapted = upstream_client.adapt_payload_for_provider(
                {"model": "test", "stream": True, "stream_options": {"include_usage": False}, "messages": [{"role": "user", "content": "hi"}]},
                ctype,
            )
            self.assertEqual(adapted["stream_options"], {"include_usage": True})

        fake_stream = _FakeStreamNoUsage([
            b'data: {"choices":[{"delta":{"content":"Hello stream world!"}}]}\n\n',
            b'data: [DONE]\n\n',
        ])
        with (
            patch.object(v1.key_rotator, "get_healthy_channels_for_model", return_value=[{"id": 3, "name": "[Gemini #01] acct3", "type": 24, "quota_scope": "per_model"}]),
            patch.object(v1.upstream_client, "send_stream_direct", new=AsyncMock(return_value=fake_stream)),
        ):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                r = await client.post(
                    "/v1/chat/completions",
                    headers={"X-Request-ID": "req-stream-est"},
                    json={"model": "gemini-3.5-flash-lite", "stream": True, "messages": [{"role": "user", "content": "Say hello in detail"}]},
                )
                await r.aread()

        self.assertEqual(r.status_code, 200)
        with database.db_connection() as conn:
            row = conn.execute(
                "SELECT prompt_tokens, completion_tokens, usage_estimated, is_stream FROM logs WHERE request_id = ?",
                ("req-stream-est",),
            ).fetchone()
        self.assertIsNotNone(row)
        self.assertGreater(row[0], 0)
        self.assertGreater(row[1], 0)
        self.assertEqual(row[2], 1)
        self.assertEqual(row[3], 1)

    async def test_04_cache_hit_and_client_4xx_and_401_logged_with_request_id(self):
        now_ts = int(time.time())
        with database.db_connection() as conn:
            conn.executemany(
                "INSERT INTO api_tokens (id, name, key, status, allowed_models, used_requests, used_tokens, created_at) VALUES (?, ?, ?, 1, '', 0, 0, ?)",
                [
                    (10, "DupName", "sk-mdd-dup-10", now_ts),
                    (11, "DupName", "sk-mdd-dup-11", now_ts),
                ],
            )
            conn.commit()
        settings_store.update_settings({"cache_enabled": True, "require_valid_token": True})

        async def ok_send(client, ch, payload, timeout=25.0, out_headers=None):
            return json.dumps({
                "id": "cmpl-cache",
                "object": "chat.completion",
                "model": payload["model"],
                "choices": [{"index": 0, "message": {"role": "assistant", "content": "cached answer"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 12, "completion_tokens": 4, "total_tokens": 16},
            }).encode(), 200

        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            with patch.object(v1.upstream_client, "send_non_stream_direct", side_effect=ok_send):
                r1 = await client.post(
                    "/v1/chat/completions",
                    headers={"Authorization": "Bearer sk-mdd-dup-11", "X-Request-ID": "req-miss-11"},
                    json={"model": "gemini-3.5-flash-lite", "temperature": 0.0, "messages": [{"role": "user", "content": "ping"}]},
                )
            self.assertEqual(r1.status_code, 200)
            self.assertEqual(r1.headers.get("X-MDD-Cache"), "MISS")

            r2 = await client.post(
                "/v1/chat/completions",
                headers={"Authorization": "Bearer sk-mdd-dup-11", "X-Request-ID": "req-hit-11"},
                json={"model": "gemini-3.5-flash-lite", "temperature": 0.0, "messages": [{"role": "user", "content": "ping"}]},
            )
            self.assertEqual(r2.status_code, 200)
            self.assertEqual(r2.headers.get("X-MDD-Cache"), "HIT")

            # 401 bad token logged
            r401 = await client.post(
                "/v1/chat/completions",
                headers={"Authorization": "Bearer wrong-key", "X-Request-ID": "req-auth-401"},
                json={"model": "gemini-3.5-flash-lite", "messages": [{"role": "user", "content": "hi"}]},
            )
            self.assertEqual(r401.status_code, 401)

            # Non-retryable 400 upstream error logged
            with patch.object(v1.upstream_client, "send_non_stream_direct", new=AsyncMock(return_value=(b'{"error":{"message":"bad schema"}}', 400))):
                r400 = await client.post(
                    "/v1/chat/completions",
                    headers={"Authorization": "Bearer sk-mdd-dup-11", "X-Request-ID": "req-err-400"},
                    json={"model": "gemini-3.5-flash-lite", "temperature": 0.7, "messages": [{"role": "user", "content": "bad"}]},
                )
            self.assertEqual(r400.status_code, 400)

        with database.db_connection() as conn:
            t10 = conn.execute("SELECT used_requests, used_tokens FROM api_tokens WHERE id = 10").fetchone()
            t11 = conn.execute("SELECT used_requests, used_tokens FROM api_tokens WHERE id = 11").fetchone()
            hit_row = conn.execute("SELECT cache_hit, outcome, channel_name, token_id FROM logs WHERE request_id = 'req-hit-11'").fetchone()
            err401 = conn.execute("SELECT status_code, error_class FROM error_logs WHERE request_id = 'req-auth-401'").fetchone()
            err400 = conn.execute("SELECT status_code, error_class FROM error_logs WHERE request_id = 'req-err-400'").fetchone()

        self.assertEqual(t10, (0, 0))
        self.assertEqual(t11, (2, 16))
        self.assertEqual(hit_row, (1, "cache_hit", "Response Cache", 11))
        self.assertEqual(err401, (401, "AUTH_ERROR"))
        self.assertEqual(err400, (400, "BAD_REQUEST"))

    def test_05_error_log_redacts_secrets_and_preserves_1200_chars(self):
        long_err = ("prefix-" + ("x" * 700) + "-key=gsk_aZ1234567890abcdefABCDEF1234567890abcd-end-tail-marker")
        telemetry_writer.record_error_log(
            {"id": 2, "name": "Groq #1"},
            "openai/gpt-oss-20b",
            401,
            long_err,
            request_id="req-redact-err",
            error_class="AUTH_FAILED",
        )
        with database.db_connection() as conn:
            msg, err_cls = conn.execute(
                "SELECT message, error_class FROM error_logs WHERE request_id = 'req-redact-err'"
            ).fetchone()
        self.assertNotIn("gsk_aZ", msg)
        self.assertIn("[REDACTED_SECRET]", msg)
        self.assertIn("end-tail-marker", msg)
        self.assertGreater(len(msg), 700)
        self.assertEqual(err_cls, "AUTH_FAILED")

    async def test_06_request_trace_api_correlates_all_three_tables(self):
        smart_router.log_routing_decision(
            requested="mdd-auto",
            resolved="gemini-4-hydrogen",
            reason="has_tools",
            est_tokens=150,
            has_tools=True,
            arabic_ratio=0.0,
            decision_ms=2.1,
            request_id="trace-xyz-1",
        )
        smart_router.update_routing_outcome(1, "failover", failover_used=True, final_model="gemini-3.5-flash-lite")
        telemetry_writer.record_error_log(
            {"id": 3, "name": "[Gemini #01] acct3"},
            "gemini-4-hydrogen",
            503,
            "Overloaded",
            request_id="trace-xyz-1",
            error_class="UPSTREAM_CONGESTION",
        )
        telemetry_writer.record_request_log(
            "gemini-3.5-flash-lite",
            {"id": 4, "name": "[Gemini #02] acct4"},
            100,
            40,
            1.2,
            False,
            token_name="OpenCode",
            request_id="trace-xyz-1",
            requested_model="mdd-auto",
            ttft_ms=1200.0,
        )

        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            r = await client.get("/api/trace/trace-xyz-1")
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertTrue(data["found"])
        self.assertEqual(len(data["routing"]), 1)
        self.assertEqual(len(data["errors"]), 1)
        self.assertEqual(len(data["requests"]), 1)
        self.assertEqual(data["requests"][0]["requested_model"], "mdd-auto")
        self.assertEqual(data["errors"][0]["error_class"], "UPSTREAM_CONGESTION")

    def test_07_prune_old_records_cleans_all_four_tables(self):
        now_ts = int(time.time())
        old_ts = now_ts - (40 * 86400)
        with database.db_connection() as conn:
            conn.execute(
                "INSERT INTO logs (model_name, channel_id, channel_name, prompt_tokens, completion_tokens, use_time, is_stream, created_at) VALUES ('m', 1, 'c', 1, 1, 0.1, 0, ?)",
                (old_ts,),
            )
            conn.execute(
                "INSERT INTO logs (model_name, channel_id, channel_name, prompt_tokens, completion_tokens, use_time, is_stream, created_at) VALUES ('m', 1, 'c', 1, 1, 0.1, 0, ?)",
                (now_ts,),
            )
            conn.execute(
                "INSERT INTO error_logs (channel_id, channel_name, model_name, status_code, message, created_at) VALUES (1, 'c', 'm', 502, 'old', ?)",
                (old_ts,),
            )
            conn.execute(
                "INSERT INTO error_logs (channel_id, channel_name, model_name, status_code, message, created_at) VALUES (1, 'c', 'm', 502, 'new', ?)",
                (now_ts,),
            )
            conn.execute(
                "INSERT INTO routing_log (ts, requested, resolved, reason, est_tokens, has_tools, arabic_ratio, decision_ms) VALUES (?, 'mdd-auto', 'm', 'r', 10, 0, 0.0, 1.0)",
                (old_ts,),
            )
            conn.execute(
                "INSERT INTO routing_log (ts, requested, resolved, reason, est_tokens, has_tools, arabic_ratio, decision_ms) VALUES (?, 'mdd-auto', 'm', 'r', 10, 0, 0.0, 1.0)",
                (now_ts,),
            )
            conn.execute("INSERT INTO thought_signatures (tool_call_id, signature, created_at) VALUES ('old_tc', 'sig1', ?)", (old_ts,))
            conn.execute("INSERT INTO thought_signatures (tool_call_id, signature, created_at) VALUES ('new_tc', 'sig2', ?)", (now_ts,))
            conn.commit()

        stats = telemetry_writer.prune_old_records(log_days=30, error_days=14, routing_days=30, sig_days=7)
        self.assertEqual(stats["logs_deleted"], 1)
        self.assertEqual(stats["errors_deleted"], 1)
        self.assertEqual(stats["routing_deleted"], 1)
        self.assertEqual(stats["signatures_deleted"], 1)
        self.assertEqual(stats["deleted_rows"], 4)

    def test_08_monitor_uses_anonymous_not_sk_madad(self):
        telemetry_writer.record_request_log(
            "gemini-3.5-flash-lite",
            {"id": 3, "name": "[Gemini #01] acct3"},
            10,
            5,
            0.3,
            False,
            token_name="",
        )
        mon = monitor_service.get_live_monitor()
        node3 = next(n for n in mon["nodes"] if n["id"] == 3)
        self.assertEqual(node3["current_user"], "anonymous")
        self.assertTrue(any(u["user"] == "anonymous" for u in mon["active_users"]))

    async def test_09_terminal_vs_recovered_error_filtering_and_success_rate(self):
        telemetry_writer.record_request_log(
            "gemini-3.5-flash-lite",
            {"id": 4, "name": "[Gemini #02] acct4"},
            100,
            50,
            1.5,
            False,
            request_id="req-ok-recov",
            requested_model="mdd-coder",
        )
        telemetry_writer.record_error_log(
            {"id": 3, "name": "[Gemini #01] acct3"},
            "gemini-4-hydrogen",
            503,
            "Transient 503",
            request_id="req-ok-recov",
            error_class="UPSTREAM_CONGESTION",
            is_terminal=False,
            stage="hedged_race",
            duration_ms=412.5,
        )
        telemetry_writer.record_error_log(
            {"id": 3, "name": "[Gemini #01] acct3"},
            "gemini-3.6-flash",
            504,
            "ReadTimeout",
            request_id="req-term-1",
            error_class="TIMEOUT",
            is_terminal=False,
            stage="sequential",
            duration_ms=20001.0,
        )
        telemetry_writer.mark_last_error_terminal("req-term-1")

        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            r_all = await client.get("/api/errors?severity=all")
            r_term = await client.get("/api/errors?severity=terminal")
            r_recov = await client.get("/api/errors?severity=recovered")
            r_status = await client.get("/api/status")

        self.assertEqual(r_all.json()["total"], 2)
        self.assertEqual(r_all.json()["summary"]["terminal_errors"], 1)
        self.assertEqual(r_all.json()["summary"]["recovered_errors"], 1)
        self.assertEqual(r_term.json()["total"], 1)
        self.assertEqual(r_term.json()["items"][0]["request_id"], "req-term-1")
        self.assertTrue(r_term.json()["items"][0]["is_terminal"])
        self.assertEqual(r_recov.json()["total"], 1)
        self.assertEqual(r_recov.json()["items"][0]["request_id"], "req-ok-recov")
        self.assertEqual(r_recov.json()["items"][0]["duration_ms"], 412.5)

        telem = r_status.json()["telemetry"]
        # 1 success vs 1 terminal error => 50.0% (NOT counting recovered retry error!)
        self.assertEqual(telem["terminal_errors_today"], 1)
        self.assertEqual(telem["channel_retries_today"], 1)
        self.assertEqual(telem["success_rate"], 50.0)
        self.assertEqual(telem["p50_latency_sec"], 1.5)
        self.assertEqual(telem["p95_latency_sec"], 1.5)

    async def test_10_request_attempts_waterfall_trace_and_clear_all(self):
        telemetry_writer.record_attempt(
            "req-wf-1",
            1,
            "hedged_race",
            "gemini-4-hydrogen",
            {"id": 3, "name": "[Gemini #01] acct3"},
            status_code=503,
            error_class="UPSTREAM_CONGESTION",
            outcome="error",
            duration_ms=1250.0,
        )
        telemetry_writer.record_attempt(
            "req-wf-1",
            2,
            "sequential",
            "gemini-3.5-flash-lite",
            {"id": 4, "name": "[Gemini #02] acct4"},
            status_code=200,
            outcome="ok",
            ttft_ms=820.0,
            duration_ms=2150.0,
        )

        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            r_trace = await client.get("/api/trace/req-wf-1")
            self.assertEqual(r_trace.status_code, 200)
            tr = r_trace.json()
            self.assertTrue(tr["found"])
            self.assertEqual(len(tr["attempts"]), 2)
            self.assertEqual(tr["attempts"][0]["attempt_no"], 1)
            self.assertEqual(tr["attempts"][1]["outcome"], "ok")
            self.assertEqual(tr["attempts"][1]["ttft_ms"], 820.0)

            r_clear = await client.delete("/api/logs")
            self.assertEqual(r_clear.status_code, 200)
            self.assertGreaterEqual(r_clear.json()["attempts_deleted"], 2)

    def test_11_rotating_jsonl_logger_writes_redacted_json(self):
        import logging
        import tempfile
        from pathlib import Path
        from app.core import logging_setup

        with tempfile.TemporaryDirectory() as tmp:
            jpath = Path(tmp) / "gw.jsonl"
            with patch.dict("os.environ", {"MDD_JSON_LOG_FILE": str(jpath)}):
                logging_setup.configure_logging("INFO", force=True)
                logging.getLogger("test_json").info("secret leaked gsk_1234567890abcdef1234567890abcdef here")
                for h in list(logging.getLogger().handlers):
                    if getattr(h, "_mdd_jsonl", False):
                        h.flush()
                        h.close()
                        logging.getLogger().removeHandler(h)
            logging_setup._CONFIGURED = False
            logging_setup.configure_logging("INFO", force=True)

            lines = [json.loads(line) for line in jpath.read_text(encoding="utf-8").splitlines() if line.strip()]
            self.assertTrue(any("[REDACTED_SECRET]" in row["message"] and "gsk_" not in row["message"] for row in lines))
