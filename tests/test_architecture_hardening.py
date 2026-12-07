import asyncio
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import httpx

from app.core import (
    adaptive_engine,
    analytics,
    context_optimizer,
    council,
    database,
    discovery,
    hedged_racer,
    key_rotator,
    logs_query,
    monitor_service,
    quota_tracker,
    registry,
    session_engine,
    settings_store,
    smart_router,
    upstream_client,
)
from app.main import app
from app.routers import v1


class _FakeStreamResp:
    def __init__(self, status_code: int = 200, chunks: list[bytes] | None = None, headers: dict | None = None, body: bytes = b""):
        self.status_code = status_code
        self._chunks = chunks or []
        self.headers = headers or {}
        self._body = body
        self.closed = False

    async def aread(self) -> bytes:
        return self._body

    async def aclose(self) -> None:
        self.closed = True

    async def aiter_bytes(self):
        for c in self._chunks:
            yield c


class TestArchitectureHardening(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self._db_path = Path(self._tmpdir.name) / "arch_test.db"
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
        session_engine._sessions.clear()
        smart_router._health_registry.clear()
        hedged_racer._total_vip_ts.clear()
        hedged_racer._hedged_ts.clear()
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
                    (1, "[OpenRouter #01] acct1", 20, "sk-or-test-1", "or111111", "or_acct1", "acct1", "per_channel", "UTC", now_ts),
                    (2, "[Groq #01] acct2", 1, "gsk-test-2", "gq222222", "groq_acct2", "acct2", "per_model", "UTC", now_ts),
                    (3, "[Gemini #01] acct3", 24, "AIza-test-3", "gm333333", "gem_acct3", "acct3", "per_model", "America/Los_Angeles", now_ts),
                    (4, "[Gemini #02] acct4", 24, "AIza-test-4", "gm444444", "gem_acct4", "acct4", "per_model", "America/Los_Angeles", now_ts),
                ],
            )
            conn.commit()
        discovery.seed_foundation_from_ssot()
        with database.db_connection() as conn:
            for cid, mid, rpm, rpd, itpm in [
                (1, "*", 20, 50, None),
                (1, "nvidia/nemotron-3.5-super-vl:free", 20, 50, None),
                (1, "stealth/tinsel-alpha", 20, 50, None),
                (2, "openai/gpt-oss-120b", 30, 1000, 7000),
                (2, "openai/gpt-oss-20b", 30, 1000, 7000),
                (2, "qwen/qwen3.8-27b", 30, 1000, None),
                (2, "canopylabs/orpheus-v1-english", 10, 100, None),
                (3, "gemini-4-hydrogen", 15, 100, None),
                (3, "gemini-3.6-flash", 5, 20, None),
                (3, "gemini-3.5-flash-lite", 15, 20, None),
                (4, "gemini-3.5-flash-lite", 15, 20, None),
                (4, "gemini-4-hydrogen", 15, 100, None),
            ]:
                if mid != "*" and registry.get_model(mid) is None:
                    registry.upsert_model_to_db(conn, mid, {
                        "provider_type": 20 if cid == 1 else (1 if cid == 2 else 24),
                        "display_name": mid,
                        "owned_by": "test",
                        "endpoint_kind": "chat",
                        "context_window": 128000,
                        "max_output_tokens": 8192,
                        "capabilities": {"tools": True, "vision": False, "reasoning": False, "structured_outputs": True},
                        "status": "active",
                    })
                conn.execute(
                    """INSERT INTO channel_model_limits (
                           channel_id, model_id, entitlement, rpm_limit, rpd_limit, tpm_limit, itpm_limit, limit_source, verified_at
                       ) VALUES (?, ?, 'verified', ?, ?, ?, ?, 'ssot_profile', ?)
                       ON CONFLICT(channel_id, model_id) DO UPDATE SET
                           entitlement='verified',
                           rpm_limit=COALESCE(excluded.rpm_limit, channel_model_limits.rpm_limit),
                           rpd_limit=COALESCE(excluded.rpd_limit, channel_model_limits.rpd_limit),
                           tpm_limit=COALESCE(excluded.tpm_limit, channel_model_limits.tpm_limit),
                           itpm_limit=COALESCE(excluded.itpm_limit, channel_model_limits.itpm_limit)""",
                    (cid, mid, rpm, rpd, 8000 if cid == 2 else None, itpm, now_ts),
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
        session_engine._sessions.clear()
        smart_router._health_registry.clear()
        self._db_patch.stop()
        self._tmpdir.cleanup()

    def test_01_session_escalation_never_picks_38_and_sticky_checks_per_model(self):
        msgs = [
            {"role": "user", "content": "Inspect file"},
            {"role": "assistant", "content": None, "tool_calls": [{"id": "tc1", "type": "function", "function": {"name": "read_file", "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": "tc1", "content": "same error result"},
        ]
        sid = "sess-loop-test"
        escalated_model = None
        for i in range(3):
            is_loop, cand = session_engine.check_loop_escalation(
                sid, msgs, has_tools=True, current_model="gemini-3.5-flash-lite", wants_json=True, est_tokens=400
            )
            if is_loop:
                escalated_model = cand
        self.assertIsNotNone(escalated_model)
        self.assertNotIn(escalated_model, ("gemini-3.8-flash", "gemini-3.7-flash", "gemini-3.5-flash-lite"))

        # Sticky check must inspect per-(channel, model) health, not only channel '*'
        session_engine.record_session_success("sess-sticky", "gemini-3.6-flash", 3)
        quota_tracker.record_error(
            3, 24, "gemini-3.6-flash", 429,
            body='{"error":{"message":"Quota exceeded for metric: generate_requests_per_model_per_day, limit: 20"}}',
        )
        mod, cid = session_engine.get_sticky_affinity("sess-sticky")
        self.assertEqual(mod, "gemini-3.6-flash")
        self.assertIsNone(cid)

        session_engine.record_session_success("sess-sticky-ok", "gemini-4-hydrogen", 3)
        mod2, cid2 = session_engine.get_sticky_affinity("sess-sticky-ok")
        self.assertEqual(mod2, "gemini-4-hydrogen")
        self.assertEqual(cid2, 3)

    async def test_02_council_uses_quota_leases_telemetry_and_dynamic_itpm(self):
        called_models = []

        async def fake_send(client, ch, payload, timeout=45.0, out_headers=None):
            called_models.append(payload["model"])
            if out_headers is not None and ch["type"] == 1:
                out_headers.update({"x-ratelimit-remaining-requests": "997", "x-ratelimit-limit-requests": "1000"})
            if payload["model"] == "gemini-4-hydrogen":
                # Simulate inline HTTP-200 error that unified execution must catch
                return b'{"error":{"code":503,"message":"Provider overloaded"}}', 200
            return json.dumps({
                "id": "cmpl-ok",
                "object": "chat.completion",
                "model": payload["model"],
                "choices": [{"index": 0, "message": {"role": "assistant", "content": f"insight from {payload['model']}"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 50, "completion_tokens": 30, "total_tokens": 80},
            }).encode(), 200

        with patch.object(upstream_client, "send_non_stream_direct", side_effect=fake_send):
            body, model_used = await council.run_hybrid_council(
                app.state.http_client,
                {"model": "mdd-council", "messages": [{"role": "user", "content": "Compare caching vs indexing"}]},
                est_tokens=8000,  # exceeds Groq 7000 ITPM -> gpt-oss-120b skipped dynamically!
                token_name="CouncilUser",
            )

        self.assertIsNotNone(body)
        self.assertNotIn("openai/gpt-oss-120b", called_models)
        # gemini-4-hydrogen returned inline 503 error -> recorded in error_logs and excluded from synthesis
        with database.db_connection() as conn:
            ok_rows = conn.execute("SELECT model_name, token_name, prompt_tokens FROM logs").fetchall()
            err_rows = conn.execute("SELECT model_name, status_code FROM error_logs").fetchall()
        self.assertTrue(any(r[0] == "nvidia/nemotron-3.5-super-vl:free" and r[1] == "CouncilUser" and r[2] == 50 for r in ok_rows))
        self.assertTrue(any(r[0] == "gemini-4-hydrogen" and r[1] == 503 for r in err_rows))
        self.assertTrue(
            not quota_tracker.is_scope_healthy(3, model_id="gemini-4-hydrogen")
            or not quota_tracker.is_scope_healthy(4, model_id="gemini-4-hydrogen")
        )

    async def test_03_hedged_racer_rejects_inline_http200_error_on_first_chunk(self):
        ch1 = {"id": 3, "name": "ch3", "type": 24}
        ch2 = {"id": 4, "name": "ch4", "type": 24}
        payload = {"model": "gemini-3.5-flash-lite", "messages": [{"role": "user", "content": "hi"}], "stream": True}

        async def fake_stream(client, ch, p, timeout=45.0):
            if ch["id"] == 3:
                await asyncio.sleep(0.12)
                return _FakeStreamResp(200, [b'data: {"error":{"code":503,"message":"Model overloaded"}}\n\n'])
            await asyncio.sleep(0.18)
            return _FakeStreamResp(200, [b'data: {"choices":[{"delta":{"content":"healthy"}}]}\n\n'])

        with patch.object(upstream_client, "send_stream_direct", side_effect=fake_stream), \
             patch.object(hedged_racer, "_MIN_DEADLINE_SEC", 0.05), \
             patch.object(hedged_racer, "_MAX_DEADLINE_SEC", 0.05):
            res = await hedged_racer.race_first_chunk(app.state.http_client, ch1, ch2, payload, est_tokens=32, attempt_timeout=5.0)

        self.assertTrue(res["ok"])
        self.assertEqual(res["ch"]["id"], 4)
        self.assertEqual(len(res["failures"]), 1)
        self.assertEqual(res["failures"][0]["status"], 503)
        await res["resp"].aclose()
        key_rotator.release_channel_quota(res["lease_id"])
        adaptive_engine.cancel_channel(4, model="gemini-3.5-flash-lite")

    async def test_04_v1_auto_alias_and_cache_key_differentiation(self):
        k1 = v1._cache_key({"model": "m", "messages": [{"role": "user", "content": "hi"}], "max_tokens": 16, "temperature": 0.0})
        k2 = v1._cache_key({"model": "m", "messages": [{"role": "user", "content": "hi"}], "max_tokens": 2048, "temperature": 0.0})
        k3 = v1._cache_key({"model": "m", "messages": [{"role": "user", "content": "hi"}], "max_tokens": 16, "temperature": 0.2})
        k4 = v1._cache_key({"model": "m", "messages": [{"role": "user", "content": "hi"}], "max_tokens": 16, "temperature": 0.0, "reasoning_effort": "high"})
        self.assertEqual(len({k1, k2, k3, k4}), 4)

        async def fake_ok(client, ch, payload, timeout=25.0, out_headers=None):
            return json.dumps({
                "id": "chatcmpl-auto",
                "object": "chat.completion",
                "model": payload["model"],
                "choices": [{"index": 0, "message": {"role": "assistant", "content": "OK"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12},
            }).encode(), 200

        transport = httpx.ASGITransport(app=app)
        with patch.object(v1.upstream_client, "send_non_stream_direct", side_effect=fake_ok):
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                r = await client.post("/v1/chat/completions", json={
                    "model": "auto",
                    "messages": [{"role": "user", "content": "Reply OK"}],
                    "max_tokens": 16,
                    "stream": False,
                })
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.headers.get("X-MDD-Original-Model"), "auto")
        self.assertNotEqual(r.headers.get("X-MDD-Model"), "auto")

    def test_05_adaptive_engine_per_model_isolation(self):
        cid = 3
        slow_model = "gemini-4-hydrogen"
        fast_model = "gemini-3.5-flash-lite"

        adaptive_engine.acquire_channel(cid, model=slow_model)
        adaptive_engine.release_channel(cid, slow_model, 429)
        adaptive_engine.acquire_channel(cid, model=fast_model)
        adaptive_engine.release_channel(cid, fast_model, 200, ttft_ms=120.0)

        snap = adaptive_engine.get_adaptive_snapshot()["aimd_channel_models"]
        slow_lim = snap[f"{cid}:{slow_model}"]["concurrency_limit"]
        fast_lim = snap[f"{cid}:{fast_model}"]["concurrency_limit"]
        self.assertEqual(slow_lim, 1.0)
        self.assertEqual(fast_lim, 2.25)

    def test_06_context_optimizer_dynamic_budget_and_tool_call_id_protection(self):
        big_alpha = "x" * 2500
        big_other = "y" * 2500
        msgs = [
            {"role": "system", "content": "sys"},
            {"role": "user", "content": "start"},
            {"role": "assistant", "content": None, "tool_calls": [{"id": "call_alpha", "type": "function", "function": {"name": "read_file", "arguments": '{"path": "src/alpha.py"}'}}]},
            {"role": "tool", "tool_call_id": "call_alpha", "content": big_alpha},  # filename NOT in content!
            {"role": "assistant", "content": None, "tool_calls": [{"id": "call_beta", "type": "function", "function": {"name": "run_cmd", "arguments": '{"cmd": "ls"}'}}]},
            {"role": "tool", "tool_call_id": "call_beta", "content": big_other},
            {"role": "assistant", "content": "ok 1"},
            {"role": "user", "content": "next 1"},
            {"role": "assistant", "content": "ok 2"},
            {"role": "user", "content": "next 2"},
            {"role": "assistant", "content": "ok 3"},
            {"role": "user", "content": "next 3"},
            {"role": "assistant", "content": "Edit alpha.py next"},
            {"role": "user", "content": "check alpha.py"},
            {"role": "assistant", "content": "checking"},
            {"role": "user", "content": "done"},
        ]
        # 16 messages -> cutoff_hard = 6: idx 3 (call_alpha) and idx 5 (call_beta) are both < 6.
        # Dynamic budget of 6000 triggers checkpoint even when est_tokens=5600 (< 28000 default),
        # while protecting call_alpha via tool_call_id!
        opt, stats = context_optimizer.optimize_context(msgs, est_tokens=5600, turn_count=2, target_token_budget=6000)
        self.assertGreater(stats["pruned_count"], 0)
        self.assertEqual(opt[3]["content"], big_alpha)  # call_alpha protected via tool_call_id!
        self.assertIn("MDD Checkpoint", opt[5]["content"])  # call_beta cleared!

    def test_07_logs_provider_filter_uses_channel_type_not_like(self):
        now_ts = int(time.time())
        with database.db_connection() as conn:
            conn.execute(
                """INSERT INTO logs (model_name, channel_id, channel_name, prompt_tokens, completion_tokens, use_time, is_stream, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                ("stealth/tinsel-alpha", 1, "[OpenRouter #01] acct1", 50, 20, 0.5, 0, now_ts),
            )
            conn.execute(
                """INSERT INTO logs (model_name, channel_id, channel_name, prompt_tokens, completion_tokens, use_time, is_stream, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                ("canopylabs/orpheus-v1-english", 2, "[Groq #01] acct2", 40, 10, 0.4, 0, now_ts),
            )
            conn.commit()

        or_logs = logs_query.get_logs_paginated(provider="openrouter")
        gq_logs = logs_query.get_logs_paginated(provider="groq")
        self.assertEqual([i["model"] for i in or_logs["items"]], ["stealth/tinsel-alpha"])
        self.assertEqual([i["model"] for i in gq_logs["items"]], ["canopylabs/orpheus-v1-english"])

    async def test_08_monitor_and_metrics_use_quota_tracker_truth(self):
        # Isolate only gemini-3.6-flash on channel 3 (partial) and ALL verified chat models on channel 4 (full)
        quota_tracker.record_error(
            3, 24, "gemini-3.6-flash", 429,
            body='{"error":{"message":"Quota exceeded for metric: generate_requests_per_model_per_day, limit: 20"}}',
        )
        with database.db_connection() as conn:
            ch4_models = [
                r[0]
                for r in conn.execute(
                    """SELECT cml.model_id FROM channel_model_limits cml
                       LEFT JOIN models_catalog mc ON mc.model_id = cml.model_id
                       WHERE cml.channel_id = 4 AND cml.model_id != '*'
                             AND cml.entitlement = 'verified'
                             AND COALESCE(mc.endpoint_kind, 'chat') = 'chat'"""
                ).fetchall()
            ]
        for m in ch4_models:
            quota_tracker.record_error(
                4, 24, m, 429,
                body='{"error":{"message":"Quota exceeded for metric: generate_requests_per_model_per_day, limit: 20"}}',
            )
        # Simulate Groq channel 2 header usage in sliding window (800 tokens used of channel max TPM limit)
        lid = quota_tracker.reserve_quota(2, est_tokens=800, model_id="openai/gpt-oss-20b")
        quota_tracker.commit_quota(lid, actual_tokens=800)

        mon = monitor_service.get_live_monitor()
        nodes = {n["id"]: n for n in mon["nodes"]}
        self.assertEqual(nodes[3]["blocked_models_count"], 1)
        self.assertIn("gemini-3.6-flash", nodes[3]["isolated_models"])
        self.assertNotEqual(nodes[3]["state"], "isolated")
        self.assertEqual(nodes[4]["state"], "isolated")

        live = await analytics.get_live_metrics(app.state.http_client)
        self.assertEqual(live["telemetry"]["groq_tpm_limit"], 8000)
        self.assertEqual(live["telemetry"]["groq_tpm_used"], 800)
        self.assertEqual(live["telemetry"]["groq_tpm_remaining"], live["telemetry"]["groq_tpm_limit"] - 800)

    async def test_09_api_test_channel_records_headers_and_detects_inline_error(self):
        # Test Groq channel 2 returning inline HTTP-200 error + headers
        async def fake_inline(client, ch, payload, timeout=15.0, out_headers=None):
            self.assertNotIn("gemini", payload["model"])
            if out_headers is not None:
                out_headers.update({"x-ratelimit-remaining-requests": "950", "x-ratelimit-limit-requests": "1000"})
            return b'{"error":{"code":429,"message":"Rate limit exceeded"}}', 200

        transport = httpx.ASGITransport(app=app)
        with patch.object(upstream_client, "send_non_stream_direct", side_effect=fake_inline):
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                r = await client.post("/api/channels/2/test")

        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertFalse(data["success"])
        self.assertEqual(data["status_code"], 429)
        self.assertFalse(quota_tracker.is_scope_healthy(2, model_id=data["model"]))
