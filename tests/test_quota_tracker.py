import asyncio
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import httpx

from app.core import canary_prober, database, discovery, key_rotator, quota_tracker, quotas, settings_store, upstream_client
from app.main import app
from app.routers import v1


class _FakeAsyncHTTPClient:
    """Minimal mock client for canary OpenRouter /auth/key sync."""

    def __init__(self, remaining: int = 33):
        self.remaining = remaining

    async def get(self, url, headers=None, timeout=15.0):
        rem = self.remaining

        class _Resp:
            status_code = 200
            text = ""

            def json(self_inner):
                return {
                    "data": {
                        "free_model_daily_requests": {
                            "limit": 50,
                            "used": 50 - rem,
                            "remaining": rem,
                        },
                        "is_free_tier": True,
                        "workspace_id": "ws-or-test",
                    }
                }

        return _Resp()


class TestQuotaTrackerAndEnforcement(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self._db_path = Path(self._tmpdir.name) / "quota_test.db"
        self._db_patch = patch.object(database, "MDD_DB_PATH", self._db_path)
        self._db_patch.start()
        database._wal_initialized_paths.clear()
        settings_store._CACHE = None
        key_rotator.invalidate_cache()
        quota_tracker.clear_memory_state()
        quota_tracker._hydrated_db_path = None

        database.init_db()
        now_ts = int(time.time())
        conn = database.get_connection()
        conn.executemany(
            """INSERT INTO channels (
                   id, name, type, key, key_fingerprint, base_url,
                   tier, account_group, owner_label, quota_scope, reset_timezone,
                   status, priority, created_at
               ) VALUES (?, ?, ?, ?, ?, '', 'free', ?, ?, ?, ?, 1, 10, ?)""",
            [
                (1, "[OpenRouter #1] or@test.com", 20, "sk-or-v1-test", "fp01", "or_1", "or@test.com", "per_channel", "UTC", now_ts),
                (2, "[Groq #1] groq@test.com", 1, "gsk_test", "fp02", "groq_1", "groq@test.com", "per_model", "UTC", now_ts),
                (3, "[Gemini #1] gem@test.com", 24, "AQ.Ab8test1", "fp03", "gem_1", "gem@test.com", "per_model", "America/Los_Angeles", now_ts),
                (4, "[Gemini #2] gem2@test.com", 24, "AQ.Ab8test2", "fp04", "gem_2", "gem2@test.com", "per_model", "America/Los_Angeles", now_ts),
            ],
        )
        conn.commit()
        conn.close()
        discovery.seed_foundation_from_ssot()
        quota_tracker.hydrate_from_db(force=True)
        key_rotator.invalidate_cache()

    def tearDown(self):
        key_rotator.invalidate_cache()
        quota_tracker.clear_memory_state()
        quota_tracker._hydrated_db_path = None
        settings_store._CACHE = None
        self._db_patch.stop()
        self._tmpdir.cleanup()

    def test_01_surgical_per_model_isolation_gemini(self):
        # Channel 3 fails on gemini-3.5-flash with daily quota exhaustion (limit: 20)
        err_body = b'{"error":{"message":"Quota exceeded for metric: generate_requests_per_model_per_day, limit: 20"}}'
        res = key_rotator.mark_key_failure(
            3,
            429,
            model_id="gemini-3.5-flash",
            body=err_body,
            provider_type=24,
            quota_scope="per_model",
        )
        self.assertEqual(res["error_class"], "DAILY_EXHAUSTED")
        self.assertEqual(res["scope_key"], "gemini-3.5-flash")
        self.assertEqual(res["state"], "EXHAUSTED_DAILY")

        # Channel 3 is blocked ONLY for gemini-3.5-flash; Channel 4 remains healthy for it
        flash_cids = [c["id"] for c in key_rotator.get_channels_for_model("gemini-3.5-flash")]
        self.assertEqual(flash_cids, [4])

        # Channel 3 remains completely healthy for gemini-4-hydrogen and gemini-3.5-flash-lite
        self.assertTrue(key_rotator.is_key_healthy(3, model_id="gemini-4-hydrogen"))
        h2_cids = {c["id"] for c in key_rotator.get_channels_for_model("gemini-4-hydrogen")}
        self.assertEqual(h2_cids, {3, 4})

    def test_02_auto_learning_and_manual_precedence(self):
        # Set a manual limit on channel 4 / gemini-3.5-flash first
        conn = database.get_connection()
        conn.execute(
            "UPDATE channel_model_limits SET rpd_limit = 999, limit_source = 'manual' "
            "WHERE channel_id = 4 AND model_id = 'gemini-3.5-flash'"
        )
        conn.commit()
        conn.close()

        # Non-manual channel 3 learns new RPD=25 from error
        quota_tracker.record_error(
            3,
            24,
            "gemini-3.5-flash",
            429,
            body=b'{"error":{"message":"Quota exceeded for metric: requests_per_day, limit: 25"}}',
            quota_scope="per_model",
        )
        # Manual channel 4 sees error with limit: 20, must NOT overwrite 999
        quota_tracker.record_error(
            4,
            24,
            "gemini-3.5-flash",
            429,
            body=b'{"error":{"message":"Quota exceeded for metric: requests_per_day, limit: 20"}}',
            quota_scope="per_model",
        )
        # Channel 3 learns quota_zero on gemini-3.6-flash when limit: 0 is seen
        quota_tracker.record_error(
            3,
            24,
            "gemini-3.6-flash",
            429,
            body=b'{"error":{"message":"Quota exceeded for metric: generate_requests_per_model_per_day, limit: 0"}}',
            quota_scope="per_model",
        )

        conn2 = database.get_connection()
        r3 = conn2.execute(
            "SELECT rpd_limit, limit_source FROM channel_model_limits WHERE channel_id=3 AND model_id='gemini-3.5-flash'"
        ).fetchone()
        r4 = conn2.execute(
            "SELECT rpd_limit, limit_source FROM channel_model_limits WHERE channel_id=4 AND model_id='gemini-3.5-flash'"
        ).fetchone()
        r_qz = conn2.execute(
            "SELECT entitlement, rpd_limit FROM channel_model_limits WHERE channel_id=3 AND model_id='gemini-3.6-flash'"
        ).fetchone()
        conn2.close()

        self.assertEqual(r3, (25, "error_learned"))
        self.assertEqual(r4, (999, "manual"))
        self.assertEqual(r_qz, ("quota_zero", 0))

    def test_03_openrouter_dual_scope_shared_pool_vs_daily_limit(self):
        # Seed remaining_rpd=10 on (1, '*') as if fetched from /auth/key
        conn = database.get_connection()
        conn.execute(
            """INSERT INTO quota_runtime_state (channel_id, model_id, state, remaining_rpd, last_header_ts, updated_at)
               VALUES (1, '*', 'OK', 10, ?, ?)""",
            (int(time.time()), int(time.time())),
        )
        conn.commit()
        conn.close()
        quota_tracker.hydrate_from_db(force=True)

        # Shared upstream congestion on gemma-4-31b-it:free ONLY isolates that model
        res_pool = quota_tracker.record_error(
            1,
            20,
            "google/gemma-4-31b-it:free",
            429,
            body=b'{"error":{"message":"Provider returned error","metadata":{"raw":"google/gemma-4-31b-it:free is temporarily rate-limited upstream (upstream_provider_shared_pool)"}}}',
            quota_scope="per_channel",
        )
        self.assertEqual(res_pool["error_class"], "UPSTREAM_CONGESTION")
        self.assertEqual(res_pool["scope_key"], "google/gemma-4-31b-it:free")
        self.assertFalse(key_rotator.is_key_healthy(1, model_id="google/gemma-4-31b-it:free"))
        self.assertTrue(key_rotator.is_key_healthy(1, model_id="nvidia/nemotron-3.5-super-vl:free"))

        # Optimistic commit decrements remaining_rpd on '*'
        lid = key_rotator.reserve_channel_quota(1, est_tokens=500, model_id="nvidia/nemotron-3.5-super-vl:free", quota_scope="per_channel", provider_type=20)
        key_rotator.commit_channel_quota(lid, actual_tokens=150)
        self.assertEqual(quota_tracker._runtime_states[(1, "*")].remaining_rpd, 9)

        # free-models-per-day isolates entire '*' channel pool
        res_daily = quota_tracker.record_error(
            1,
            20,
            "nvidia/nemotron-3.5-super-vl:free",
            429,
            body=b'{"error":{"message":"Rate limit exceeded: free-models-per-day"}}',
            quota_scope="per_channel",
        )
        self.assertEqual(res_daily["scope_key"], "*")
        self.assertEqual(res_daily["state"], "EXHAUSTED_DAILY")
        self.assertFalse(key_rotator.is_key_healthy(1, model_id="openrouter/free"))

    def test_04_groq_itpm_gate_output_cap_and_live_headers(self):
        # Pre-flight skips qwen/qwen3.8-27b when est_tokens exceeds ITPM=7000
        ok_list = key_rotator.get_channels_for_model("qwen/qwen3.8-27b", est_tokens=1500)
        self.assertEqual([c["id"] for c in ok_list], [2])

        too_big = key_rotator.get_channels_for_model("qwen/qwen3.8-27b", est_tokens=7500)
        self.assertEqual(too_big, [])

        # Output cap enforcement clamps max_tokens at 950 (or fills 950 if absent)
        ch2 = ok_list[0]
        cap = key_rotator.get_model_output_cap(ch2, "qwen/qwen3.8-27b")
        self.assertEqual(cap, 950)
        adapted = upstream_client.adapt_payload_for_provider(
            {"model": "qwen/qwen3.8-27b", "messages": [{"role": "user", "content": "hi"}], "max_tokens": 4096},
            1,
            max_output_cap=cap,
        )
        self.assertEqual(adapted["max_tokens"], 950)

        # Live Groq headers update remaining_rpd, remaining_tpm, and channel_model_limits
        parsed = quota_tracker.record_response_headers(
            2,
            1,
            "qwen/qwen3.8-27b",
            {
                "x-ratelimit-limit-requests": "1000",
                "x-ratelimit-remaining-requests": "988",
                "x-ratelimit-limit-tokens": "8000",
                "x-ratelimit-remaining-tokens": "7400",
                "x-ratelimit-reset-requests": "1m26s",
                "x-ratelimit-reset-tokens": "500ms",
            },
            quota_scope="per_model",
        )
        self.assertEqual(parsed["remaining_rpd"], 988)
        st = quota_tracker._runtime_states[(2, "qwen/qwen3.8-27b")]
        self.assertEqual(st.remaining_rpd, 988)
        self.assertEqual(st.remaining_tpm, 7400)

        # 413 PAYLOAD_TOO_LARGE auto-learns ITPM without placing channel/model on cooldown
        res_413 = quota_tracker.record_error(
            2,
            1,
            "openai/gpt-oss-120b",
            413,
            body=b"Request too large for model on input tokens per minute (ITPM): Limit 7500, Requested 9000",
            quota_scope="per_model",
        )
        self.assertEqual(res_413["error_class"], "PAYLOAD_TOO_LARGE")
        self.assertEqual(res_413["state"], "OK")
        self.assertTrue(key_rotator.is_key_healthy(2, model_id="openai/gpt-oss-120b"))
        conn = database.get_connection()
        learned_itpm = conn.execute(
            "SELECT itpm_limit, limit_source FROM channel_model_limits WHERE channel_id=2 AND model_id='openai/gpt-oss-120b'"
        ).fetchone()
        conn.close()
        self.assertEqual(learned_itpm, (7500, "error_learned"))

    def test_05_persistence_across_restart_and_auto_rollover(self):
        # Persist EXHAUSTED_DAILY block on (3, 'gemini-3.5-flash')
        quota_tracker.record_error(
            3,
            24,
            "gemini-3.5-flash",
            429,
            body=b'{"error":{"message":"Quota exceeded for metric: requests_per_day, limit: 20"}}',
            quota_scope="per_model",
        )
        # Simulate process restart: wipe memory and re-hydrate from SQLite
        quota_tracker.clear_memory_state()
        quota_tracker._hydrated_db_path = None
        quota_tracker.hydrate_from_db(force=True)
        self.assertFalse(key_rotator.is_key_healthy(3, model_id="gemini-3.5-flash"))

        # Fast-forward past blocked_until -> automatic rollover restores OK
        blk = quota_tracker._runtime_states[(3, "gemini-3.5-flash")].blocked_until
        self.assertIsNotNone(blk)
        rolled = quota_tracker.rollover_expired_states(now_unix=blk + 5.0)
        self.assertGreaterEqual(rolled, 1)
        self.assertTrue(key_rotator.is_key_healthy(3, model_id="gemini-3.5-flash"))

    async def test_06_v1_end_to_end_headers_isolation_and_quotas_api(self):
        # Use /v1/chat/completions with fake Groq response headers on success & Gemini 429 isolation
        async def fake_post(request: httpx.Request):
            url = str(request.url)
            if "groq.com" in url:
                return httpx.Response(
                    200,
                    json={
                        "id": "chatcmpl-1",
                        "choices": [{"message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}],
                        "usage": {"prompt_tokens": 12, "completion_tokens": 8},
                    },
                    headers={
                        "x-ratelimit-limit-requests": "1000",
                        "x-ratelimit-remaining-requests": "995",
                        "x-ratelimit-limit-tokens": "8000",
                        "x-ratelimit-remaining-tokens": "7800",
                    },
                )
            body_bytes = request.content or b""
            if b"gemini-3.5-flash\"" in body_bytes:
                return httpx.Response(
                    429,
                    json={"error": {"message": "Quota exceeded for metric: generate_requests_per_model_per_day, limit: 20"}},
                )
            return httpx.Response(
                200,
                json={
                    "id": "chatcmpl-fallback",
                    "choices": [{"message": {"role": "assistant", "content": "fallback ok"}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 5, "completion_tokens": 5},
                },
            )

        app.state.http_client = httpx.AsyncClient(transport=httpx.MockTransport(fake_post))
        try:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                with patch.object(v1, "_authenticate_client_token", return_value=(True, "tok", "")):
                    r_groq = await client.post(
                        "/v1/chat/completions",
                        json={"model": "qwen/qwen3.8-27b", "stream": False, "messages": [{"role": "user", "content": "hi"}], "max_tokens": 2500},
                    )
                    self.assertEqual(r_groq.status_code, 200)

                    # Verify live Groq headers saved in quota_runtime_state
                    st_groq = quota_tracker._runtime_states[(2, "qwen/qwen3.8-27b")]
                    self.assertEqual(st_groq.remaining_rpd, 995)

                    # Check /api/quotas/matrix and /api/quotas/reset-state
                    r_mat = await client.get("/api/quotas/matrix")
                    self.assertEqual(r_mat.status_code, 200)
                    mat = r_mat.json()
                    self.assertEqual(mat["safety_ratio"], 0.8)
                    groq_ch = next(c for c in mat["channels"] if c["id"] == 2)
                    qwen_entry = next(m for m in groq_ch["models"] if m["model_id"] == "qwen/qwen3.8-27b")
                    self.assertEqual(qwen_entry["max_output_cap"], 950)
                    self.assertEqual(qwen_entry["remaining_rpd"], 995)

                    # Trigger Gemini 429 on gemini-3.5-flash -> isolates gemini-3.5-flash on both keys & fails over cleanly to 200 on another model
                    r_gem = await client.post(
                        "/v1/chat/completions",
                        json={"model": "gemini-3.5-flash", "stream": False, "messages": [{"role": "user", "content": "hi"}]},
                    )
                    self.assertEqual(r_gem.status_code, 200)
                    self.assertFalse(key_rotator.is_key_healthy(3, model_id="gemini-3.5-flash"))
                    self.assertFalse(key_rotator.is_key_healthy(4, model_id="gemini-3.5-flash"))
                    self.assertTrue(key_rotator.is_key_healthy(3, model_id="gemini-4-hydrogen"))

                    # Check /api/quotas/reset-state respects include_daily=false vs true
                    r_rst_no = await client.post("/api/quotas/reset-state", json={"channel_id": 3, "include_daily": False})
                    self.assertEqual(r_rst_no.status_code, 200)
                    self.assertEqual(r_rst_no.json()["cleared"], 0)
                    r_rst_yes = await client.post("/api/quotas/reset-state", json={"channel_id": 3, "include_daily": True})
                    self.assertEqual(r_rst_yes.status_code, 200)
                    self.assertEqual(r_rst_yes.json()["cleared"], 1)
                    self.assertTrue(key_rotator.is_key_healthy(3, model_id="gemini-3.5-flash"))
        finally:
            await app.state.http_client.aclose()

    async def test_07_canary_skips_low_rpd_and_syncs_openrouter(self):
        # Channel 3 gemini-3.5-flash has COOLDOWN_MINUTE expiring in 5s, rpd_limit=20 -> MUST NOT probe (avoid wasting RPD)
        st = quota_tracker.ScopeRuntimeState(
            channel_id=3,
            model_id="gemini-3.5-flash",
            state="COOLDOWN_MINUTE",
            blocked_until=time.time() + 5.0,
            consecutive_failures=1,
            updated_at=int(time.time()),
        )
        quota_tracker._runtime_states[(3, "gemini-3.5-flash")] = st
        with patch.object(upstream_client, "send_non_stream_with_headers", new=AsyncMock()) as probe_mock:
            restored = await canary_prober.probe_once(_FakeAsyncHTTPClient(33), force_or_sync=True)
            self.assertEqual(restored, 0)
            probe_mock.assert_not_called()

        # Verify OpenRouter /auth/key refreshed remaining_rpd = 33 into runtime state & quotas report
        self.assertEqual(quota_tracker._runtime_states[(1, "*")].remaining_rpd, 33)
        rep = quotas.build_quota_report()
        or_ch = rep["providers"]["OpenRouter"]["channels"][0]
        self.assertEqual(or_ch["remaining_rpd"], 33)
        self.assertEqual(or_ch["used_today"], 17)

    async def test_08_inline_errors_and_tool_schema_itpm_estimation(self):
        # 1. Non-stream HTTP 200 inline JSON error triggers failover without caching error as 200
        # 2. Heavy tool schema pushes est_tokens > 7000 ITPM -> skips Groq qwen/qwen3.8-27b pre-flight
        called_urls: list[str] = []

        async def fake_transport(request: httpx.Request):
            url = str(request.url)
            called_urls.append(url)
            if "openrouter.ai" in url:
                return httpx.Response(
                    200,
                    json={"error": {"message": "Rate limit exceeded: free-models-per-day", "code": 429}},
                )
            return httpx.Response(
                200,
                json={
                    "id": "chatcmpl-gem-ok",
                    "choices": [{"message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 20, "completion_tokens": 5},
                },
            )

        app.state.http_client = httpx.AsyncClient(transport=httpx.MockTransport(fake_transport))
        try:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                with patch.object(v1, "_authenticate_client_token", return_value=(True, "tok", "")):
                    # OpenRouter returns 200 with inline 429 error -> isolates (1, '*') and fails over to 200
                    r_inline = await client.post(
                        "/v1/chat/completions",
                        json={
                            "model": "nvidia/nemotron-3.5-super-vl:free",
                            "stream": False,
                            "messages": [{"role": "user", "content": "hi"}],
                        },
                    )
                    self.assertEqual(r_inline.status_code, 200)
                    self.assertFalse(key_rotator.is_key_healthy(1, model_id="openrouter/free"))

                    # Large tool definitions (> 28k chars -> > 7000 tokens) skip Groq ITPM=7000 completely!
                    huge_tools = [
                        {
                            "type": "function",
                            "function": {
                                "name": f"tool_{i}",
                                "description": "x" * 1000,
                                "parameters": {"type": "object", "properties": {}},
                            },
                        }
                        for i in range(30)
                    ]
                    called_urls.clear()
                    r_tools = await client.post(
                        "/v1/chat/completions",
                        json={
                            "model": "qwen/qwen3.8-27b",
                            "stream": False,
                            "messages": [{"role": "user", "content": "hi"}],
                            "tools": huge_tools,
                        },
                    )
                    self.assertFalse(any("groq.com" in u for u in called_urls))
                    self.assertEqual(r_tools.status_code, 200)
        finally:
            await app.state.http_client.aclose()

        # 3. SSE HTTP 200 inline error chunk is detected & isolates scope cleanly
        from app.core import stream_normalizer
        proc = stream_normalizer.SSEStreamProcessor()
        proc.feed(b'data: {"error":{"message":"free-models-per-day","code":429}}\n\n')
        self.assertIsNotNone(proc.inline_error)
        self.assertEqual(proc.inline_error[0], 429)


if __name__ == "__main__":
    unittest.main()
