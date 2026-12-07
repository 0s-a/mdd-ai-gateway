import asyncio
import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import httpx

from app.core import adaptive_engine, hedged_racer, key_rotator, quota_tracker, stream_normalizer, upstream_client
from app.main import app
from app.routers import v1


class _FakeStreamResponse:
    def __init__(self, status_code: int = 200, chunks: list[bytes] | None = None, headers: dict | None = None, error_on_iter: Exception | None = None, body: bytes = b""):
        self.status_code = status_code
        self._chunks = chunks or []
        self.headers = headers or {}
        self._error_on_iter = error_on_iter
        self._body = body
        self.closed = False

    async def aread(self) -> bytes:
        return self._body

    async def aclose(self) -> None:
        self.closed = True

    async def aiter_bytes(self):
        for c in self._chunks:
            yield c
        if self._error_on_iter is not None:
            raise self._error_on_iter


class TestPhase1CoreHelpers(unittest.TestCase):
    def setUp(self):
        self._test_cids = [99101, 99102, 99103]
        for cid in self._test_cids:
            adaptive_engine._aimd_by_channel.pop(cid, None)

    def tearDown(self):
        for cid in self._test_cids:
            adaptive_engine._aimd_by_channel.pop(cid, None)
        adaptive_engine._arms.clear()

    def test_01_exception_formatting_and_status_mapping(self):
        timeout_exc = httpx.ReadTimeout("")
        self.assertEqual(upstream_client.format_upstream_exception(timeout_exc), "ReadTimeout")
        self.assertEqual(upstream_client.exception_status_code(timeout_exc), 504)
        self.assertEqual(upstream_client.exception_status_code(asyncio.TimeoutError()), 504)

        conn_exc = httpx.ConnectError("dns fail")
        self.assertEqual(upstream_client.format_upstream_exception(conn_exc), "ConnectError: dns fail")
        self.assertEqual(upstream_client.exception_status_code(conn_exc), 502)

    def test_02_adapt_payload_gemini_stream_options_and_assistant_turn(self):
        # Injects stream_options for Gemini streaming
        p_stream = {
            "model": "gemini-3.5-flash",
            "stream": True,
            "messages": [{"role": "user", "content": "hi"}],
        }
        adapted = upstream_client.adapt_payload_for_provider(p_stream, 24)
        self.assertEqual(adapted.get("stream_options"), {"include_usage": True})

        # Enforces include_usage=True on streaming requests for Gemini/Groq/OpenRouter telemetry
        p_explicit = {
            "model": "gemini-3.5-flash",
            "stream": True,
            "stream_options": {"include_usage": False},
            "messages": [{"role": "user", "content": "hi"}],
        }
        self.assertEqual(
            upstream_client.adapt_payload_for_provider(p_explicit, 24).get("stream_options"),
            {"include_usage": True},
        )

        # Appends minimal user turn instead of popping substantive assistant text
        p_assistant_text = {
            "model": "gemini-3.5-flash",
            "messages": [
                {"role": "user", "content": "Draft step 1"},
                {"role": "assistant", "content": "Here is step 1."},
            ],
        }
        adapted_text = upstream_client.adapt_payload_for_provider(p_assistant_text, 24)
        self.assertEqual(len(adapted_text["messages"]), 3)
        self.assertEqual(adapted_text["messages"][1], {"role": "assistant", "content": "Here is step 1."})
        self.assertEqual(adapted_text["messages"][2], {"role": "user", "content": "Continue."})

        # Pops trailing dangling tool_calls or empty assistant message while keeping preceding turns
        p_dangling = {
            "model": "gemini-3.5-flash",
            "messages": [
                {"role": "user", "content": "Read file"},
                {"role": "assistant", "content": "   "},
                {"role": "assistant", "content": "", "tool_calls": [{"id": "tc1", "function": {"name": "f", "arguments": "{}"}}]},
            ],
        }
        adapted_dangling = upstream_client.adapt_payload_for_provider(p_dangling, 24)
        self.assertEqual(adapted_dangling["messages"], [{"role": "user", "content": "Read file"}])

    def test_03_sse_stream_processor_split_chunks_tools_usage_thought(self):
        seen_thoughts = []
        proc = stream_normalizer.SSEStreamProcessor(
            is_gemini=True,
            on_thought_obj=lambda obj: seen_thoughts.append(obj),
        )

        line1 = b'data: {"choices":[{"delta":{"tool_calls":[{"id":"c1","extra_content":{"google":{"thought_signature":"sig123"}},"function":{"name":"read","arguments":"{}"}}]}}]}\n'
        line2 = b'data: {"choices":[],"usage":{"prompt_tokens":42,"completion_tokens":17}}\n'
        trailing = b'data: {"choices":[{"delta":{"content":"ok"}}],"usage":{"prompt_tokens":42,"completion_tokens":20}}'

        # Split lines across irregular TCP boundaries
        chunks = [
            line1[:25],
            line1[25:80],
            line1[80:] + line2[:18],
            line2[18:],
            trailing[:20],
            trailing[20:],
        ]
        out = b"".join(proc.feed(c) for c in chunks)
        out += proc.flush()

        self.assertEqual(proc.prompt_tokens, 42)
        self.assertEqual(proc.completion_tokens, 20)
        self.assertEqual(len(seen_thoughts), 1)
        self.assertIn(b'"type": "function"', out)

    def test_04_adaptive_cancel_channel_no_reward(self):
        cid = 99101
        adaptive_engine.acquire_channel(cid)
        snap_before = adaptive_engine.get_adaptive_snapshot()["aimd_channels"][cid]
        self.assertEqual(snap_before["in_flight"], 1)
        init_limit = snap_before["concurrency_limit"]

        adaptive_engine.cancel_channel(cid)
        snap_after = adaptive_engine.get_adaptive_snapshot()["aimd_channels"][cid]
        self.assertEqual(snap_after["in_flight"], 0)
        self.assertEqual(snap_after["concurrency_limit"], init_limit)
        self.assertEqual(adaptive_engine.get_adaptive_snapshot()["tracked_arms"], 0)

    def test_04b_gemini_never_receives_both_max_tokens_and_max_completion_tokens(self):
        from app.core import execution

        ch = {"id": 99109, "type": 24, "model_limits": {"gemini-3.5-flash-lite": {"max_output_cap": 8192}}}
        raw = {"model": "gemini-3.5-flash-lite", "max_completion_tokens": 12000, "messages": [{"role": "user", "content": "hi"}]}
        capped = execution.apply_output_cap(raw, ch, "gemini-3.5-flash-lite")
        self.assertNotIn("max_tokens", capped)
        self.assertEqual(capped["max_completion_tokens"], 8192)

        adapted = upstream_client.adapt_payload_for_provider(capped, 24)
        self.assertNotIn("max_completion_tokens", adapted)
        self.assertEqual(adapted["max_tokens"], 8192)

        # Even if both were explicitly passed by a client, Gemini only receives min(max_tokens, mct)
        both = upstream_client.adapt_payload_for_provider(
            {"model": "gemini-3.5-flash-lite", "max_tokens": 4096, "max_completion_tokens": 2048, "messages": [{"role": "user", "content": "hi"}]},
            24,
        )
        self.assertNotIn("max_completion_tokens", both)
        self.assertEqual(both["max_tokens"], 2048)


class TestPhase1AsyncReliability(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self._test_cids = [99201, 99202]
        for cid in self._test_cids:
            adaptive_engine._aimd_by_channel.pop(cid, None)
            quota_tracker.reset_runtime_states(channel_id=cid, include_daily=True)
        adaptive_engine._aimd_by_cm.clear()
        adaptive_engine._arms.clear()
        hedged_racer._total_vip_ts.clear()
        hedged_racer._hedged_ts.clear()
        self._prev_http_client = getattr(app.state, "http_client", None)
        app.state.http_client = MagicMock()
        self._att_patch = patch.object(v1.telemetry_writer, "record_attempt", MagicMock())
        self._term_patch = patch.object(v1.telemetry_writer, "mark_last_error_terminal", MagicMock())
        self._att_patch.start()
        self._term_patch.start()

    def tearDown(self):
        self._term_patch.stop()
        self._att_patch.stop()
        for cid in self._test_cids:
            adaptive_engine._aimd_by_channel.pop(cid, None)
            quota_tracker.reset_runtime_states(channel_id=cid, include_daily=True)
        adaptive_engine._aimd_by_cm.clear()
        adaptive_engine._arms.clear()
        app.state.http_client = self._prev_http_client

    async def test_05_hedged_race_cancel_primary_and_collect_all_failures(self):
        ch1 = {"id": 99201, "name": "ch1", "type": 24}
        ch2 = {"id": 99202, "name": "ch2", "type": 24}
        payload = {"model": "gemini-3.5-flash", "messages": [{"role": "user", "content": "hi"}], "stream": True}

        # Case A: primary stalls, backup wins -> primary cancelled via cancel_channel (limit unchanged)
        async def fake_send_stream_win(client, ch, p, timeout=45.0):
            if ch["id"] == 99201:
                await asyncio.sleep(1.0)
                return _FakeStreamResponse(200, [b'data: {"choices":[]}\n'])
            return _FakeStreamResponse(200, [b'data: {"choices":[{"delta":{"content":"fast"}}]}\n'])

        with (
            patch.object(hedged_racer, "_MIN_DEADLINE_SEC", 0.02),
            patch.object(hedged_racer, "_MAX_DEADLINE_SEC", 0.02),
            patch.object(upstream_client, "send_stream_direct", side_effect=fake_send_stream_win),
        ):
            res = await hedged_racer.race_first_chunk(None, ch1, ch2, payload, est_tokens=500, attempt_timeout=2.0)

        self.assertTrue(res["ok"])
        self.assertEqual(res["ch"]["id"], 99202)
        await res["resp"].aclose()
        key_rotator.release_channel_quota(res["lease_id"])
        adaptive_engine.cancel_channel(99202)

        ch1_snap = adaptive_engine.get_adaptive_snapshot()["aimd_channels"][99201]
        self.assertEqual(ch1_snap["in_flight"], 0)
        self.assertEqual(ch1_snap["concurrency_limit"], adaptive_engine._INIT_CONCURRENCY)

        # Case B: both primary and backup fail -> failures includes BOTH channels
        async def fake_send_stream_both_fail(client, ch, p, timeout=45.0):
            if ch["id"] == 99201:
                await asyncio.sleep(0.05)
                return _FakeStreamResponse(503, body=b"primary 503")
            return _FakeStreamResponse(429, body=b"backup 429")

        with (
            patch.object(hedged_racer, "_MIN_DEADLINE_SEC", 0.01),
            patch.object(hedged_racer, "_MAX_DEADLINE_SEC", 0.01),
            patch.object(upstream_client, "send_stream_direct", side_effect=fake_send_stream_both_fail),
        ):
            res_fail = await hedged_racer.race_first_chunk(None, ch1, ch2, payload, est_tokens=500, attempt_timeout=2.0)

        self.assertFalse(res_fail["ok"])
        failed_ids = {f["ch"]["id"] for f in res_fail["failures"]}
        self.assertEqual(failed_ids, {99201, 99202})

    async def test_06_v1_non_hedged_stream_normalization_and_usage(self):
        ch = {"id": 99201, "name": "gem-1", "type": 24}
        sse_a = b'data: {"choices":[{"delta":{"tool_calls":[{"id":"c1","function":{"name":"ls",'
        sse_b = b'"arguments":"{}"}}]}}]}\n'
        sse_u1 = b'data: {"choices":[],"usage":{"prom'
        sse_u2 = b'pt_tokens":11,"completion_tokens":7}}\ndata: [DONE]\n'
        fake_resp = _FakeStreamResponse(200, chunks=[sse_a, sse_b, sse_u1, sse_u2])

        rec_log_mock = MagicMock()
        with (
            patch.object(v1, "_authenticate_client_token", return_value=(True, "tok", "")),
            patch.object(v1.settings_store, "get_setting", return_value=False),
            patch.object(v1.session_engine, "derive_session_id", return_value="sess-1"),
            patch.object(v1.session_engine, "get_session_turn_count", return_value=0),
            patch.object(v1.session_engine, "get_sticky_affinity", return_value=(None, None)),
            patch.object(v1.session_engine, "check_loop_escalation", return_value=(False, None)),
            patch.object(v1.session_engine, "record_session_success"),
            patch.object(v1.smart_router, "pick_model", new=AsyncMock(return_value=("gemini-3.5-flash", "test", 0))),
            patch.object(v1.smart_router, "record_success"),
            patch.object(v1.key_rotator, "get_healthy_channels_for_model", return_value=[ch]),
            patch.object(v1.key_rotator, "mark_key_success"),
            patch.object(v1.key_rotator, "reserve_channel_quota", return_value="lease-1"),
            patch.object(v1.key_rotator, "commit_channel_quota") as commit_mock,
            patch.object(v1.upstream_client, "send_stream_direct", new=AsyncMock(return_value=fake_resp)),
            patch.object(v1.telemetry_writer, "record_request_log", rec_log_mock),
            patch.object(v1.telemetry_writer, "record_error_log"),
        ):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                resp = await client.post(
                    "/v1/chat/completions",
                    headers={"x-mdd-pool": "background"},
                    json={"model": "mdd-auto", "stream": True, "messages": [{"role": "user", "content": "hi"}]},
                )
                body = await resp.aread()

        self.assertEqual(resp.status_code, 200)
        self.assertIn(b'"type": "function"', body)
        commit_mock.assert_called_once_with("lease-1", 18)
        rec_log_mock.assert_called_once()
        args = rec_log_mock.call_args[0]
        self.assertEqual((args[2], args[3]), (11, 7))
        self.assertEqual(adaptive_engine.get_adaptive_snapshot()["aimd_channels"][99201]["in_flight"], 0)

    async def test_07_v1_stream_exception_before_first_chunk_marks_failure(self):
        ch = {"id": 99201, "name": "gem-1", "type": 24}
        fake_resp = _FakeStreamResponse(200, chunks=[], error_on_iter=httpx.ReadTimeout(""))

        rec_fail = MagicMock()
        rec_succ = MagicMock()
        err_log = MagicMock()
        with (
            patch.object(v1, "_authenticate_client_token", return_value=(True, "tok", "")),
            patch.object(v1.settings_store, "get_setting", return_value=False),
            patch.object(v1.session_engine, "derive_session_id", return_value="sess-2"),
            patch.object(v1.session_engine, "get_session_turn_count", return_value=0),
            patch.object(v1.session_engine, "get_sticky_affinity", return_value=(None, None)),
            patch.object(v1.session_engine, "check_loop_escalation", return_value=(False, None)),
            patch.object(v1.session_engine, "record_session_success"),
            patch.object(v1.smart_router, "pick_model", new=AsyncMock(return_value=("gemini-3.5-flash", "test", 0))),
            patch.object(v1.smart_router, "record_failure", rec_fail),
            patch.object(v1.smart_router, "record_success", rec_succ),
            patch.object(v1.key_rotator, "get_healthy_channels_for_model", return_value=[ch]),
            patch.object(v1.key_rotator, "mark_key_success"),
            patch.object(v1.key_rotator, "reserve_channel_quota", return_value="lease-2"),
            patch.object(v1.key_rotator, "release_channel_quota") as rel_mock,
            patch.object(v1.upstream_client, "send_stream_direct", new=AsyncMock(return_value=fake_resp)),
            patch.object(v1.telemetry_writer, "record_request_log") as req_log,
            patch.object(v1.telemetry_writer, "record_error_log", err_log),
        ):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                resp = await client.post(
                    "/v1/chat/completions",
                    headers={"x-mdd-pool": "background"},
                    json={"model": "mdd-auto", "stream": True, "messages": [{"role": "user", "content": "hi"}]},
                )
                await resp.aread()

        rec_fail.assert_called_once_with("gemini-3.5-flash", 504)
        rec_succ.assert_not_called()
        req_log.assert_not_called()
        err_log.assert_called_once()
        self.assertEqual(err_log.call_args[0][2], 504)
        self.assertEqual(err_log.call_args[0][3], "ReadTimeout")
        rel_mock.assert_called_once_with("lease-2")
        self.assertEqual(adaptive_engine.get_adaptive_snapshot()["aimd_channels"][99201]["in_flight"], 0)

    async def test_08_v1_hedged_400_returns_immediately_without_failover(self):
        ch1 = {"id": 99201, "name": "gem-1", "type": 24}
        ch2 = {"id": 99202, "name": "gem-2", "type": 24}
        race_400 = {
            "ok": False,
            "status": 400,
            "err_body": b'{"error":{"message":"Bad schema"}}',
            "headers": {},
            "ch": ch1,
            "failures": [{"ok": False, "status": 400, "err_body": b'{"error":{"message":"Bad schema"}}', "headers": {}, "ch": ch1}],
        }

        with (
            patch.object(v1, "_authenticate_client_token", return_value=(True, "tok", "")),
            patch.object(v1.settings_store, "get_setting", return_value=False),
            patch.object(v1.session_engine, "derive_session_id", return_value="sess-3"),
            patch.object(v1.session_engine, "get_session_turn_count", return_value=0),
            patch.object(v1.session_engine, "get_sticky_affinity", return_value=(None, None)),
            patch.object(v1.session_engine, "check_loop_escalation", return_value=(False, None)),
            patch.object(v1.smart_router, "pick_model", new=AsyncMock(return_value=("gemini-3.5-flash", "test", 0))),
            patch.object(v1.smart_router, "get_failover") as failover_mock,
            patch.object(v1.key_rotator, "get_healthy_channels_for_model", return_value=[ch1, ch2]),
            patch.object(v1.key_rotator, "mark_key_failure") as mark_fail_mock,
            patch.object(v1.hedged_racer, "race_first_chunk", new=AsyncMock(return_value=race_400)),
            patch.object(v1.telemetry_writer, "record_error_log"),
        ):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                resp = await client.post(
                    "/v1/chat/completions",
                    json={"model": "mdd-auto", "stream": True, "messages": [{"role": "user", "content": "hi"}]},
                )

        self.assertEqual(resp.status_code, 400)
        self.assertIn(b"Bad schema", resp.content)
        mark_fail_mock.assert_not_called()
        failover_mock.assert_not_called()

    async def test_09_v1_request_budget_exhaustion_stops_retries_and_returns_504(self):
        ch1 = {"id": 99201, "name": "gem-1", "type": 24}
        ch2 = {"id": 99202, "name": "gem-2", "type": 24}
        calls = 0

        async def slow_timeout(*args, **kwargs):
            nonlocal calls
            calls += 1
            await asyncio.sleep(0.03)
            raise httpx.ReadTimeout("")

        with (
            patch.object(v1, "_REQUEST_BUDGET_NON_STREAM_SEC", 0.04),
            patch.object(v1, "_MIN_BUDGET_REMAINING_SEC", 0.02),
            patch.object(v1, "_authenticate_client_token", return_value=(True, "tok", "")),
            patch.object(v1.settings_store, "get_setting", return_value=False),
            patch.object(v1.session_engine, "derive_session_id", return_value="sess-4"),
            patch.object(v1.session_engine, "get_session_turn_count", return_value=0),
            patch.object(v1.session_engine, "get_sticky_affinity", return_value=(None, None)),
            patch.object(v1.session_engine, "check_loop_escalation", return_value=(False, None)),
            patch.object(v1.smart_router, "pick_model", new=AsyncMock(return_value=("gemini-3.5-flash", "test", 0))),
            patch.object(v1.smart_router, "get_failover") as failover_mock,
            patch.object(v1.smart_router, "record_failure"),
            patch.object(v1.key_rotator, "get_healthy_channels_for_model", return_value=[ch1, ch2]),
            patch.object(v1.key_rotator, "reserve_channel_quota", return_value="lease-4"),
            patch.object(v1.key_rotator, "release_channel_quota"),
            patch.object(v1.key_rotator, "mark_key_failure"),
            patch.object(v1.upstream_client, "send_non_stream_direct", side_effect=slow_timeout),
            patch.object(v1.telemetry_writer, "record_error_log"),
        ):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                resp = await client.post(
                    "/v1/chat/completions",
                    json={"model": "mdd-auto", "stream": False, "messages": [{"role": "user", "content": "hi"}]},
                )

        self.assertEqual(resp.status_code, 504)
        self.assertEqual(calls, 1)
        failover_mock.assert_not_called()
        self.assertEqual(adaptive_engine.get_adaptive_snapshot()["aimd_channels"][99201]["in_flight"], 0)

    async def test_10_concurrent_503_504_hedged_failure_fails_over_early_and_clears_sticky(self):
        ch1 = {"id": 99201, "name": "gem-1", "type": 24}
        ch2 = {"id": 99202, "name": "gem-2", "type": 24}
        ch3 = {"id": 99203, "name": "gem-3", "type": 24}
        ch_fb = {"id": 99204, "name": "gem-fb", "type": 24}

        race_504 = {
            "ok": False,
            "status": 504,
            "err_body": b"ReadTimeout",
            "headers": {},
            "ch": ch1,
            "failures": [
                {"ok": False, "status": 504, "err_body": b"ReadTimeout", "headers": {}, "ch": ch1},
                {"ok": False, "status": 503, "err_body": b"Overloaded", "headers": {}, "ch": ch2},
            ],
        }
        fb_stream = _FakeStreamResponse(
            200,
            chunks=[
                b'data: {"id":"1","choices":[{"delta":{"content":"ok"}}]}\n\n',
                b"data: [DONE]\n\n",
            ],
        )

        err_log = MagicMock()
        inv_sticky = MagicMock()

        def _channels_for(model, **kwargs):
            return [ch1, ch2, ch3] if model == "gemini-3.6-flash" else [ch_fb]

        from contextlib import ExitStack
        with ExitStack() as stack:
            for p in (
                patch.object(v1, "_authenticate_client_token", return_value=(True, "tok", "")),
                patch.object(v1.settings_store, "get_setting", return_value=False),
                patch.object(v1.session_engine, "derive_session_id", return_value="sess-5"),
                patch.object(v1.session_engine, "get_session_turn_count", return_value=2),
                patch.object(v1.session_engine, "get_sticky_affinity", return_value=("gemini-3.6-flash", 99201)),
                patch.object(v1.session_engine, "check_loop_escalation", return_value=(False, None)),
                patch.object(v1.session_engine, "invalidate_session_sticky", inv_sticky),
                patch.object(v1.session_engine, "record_session_success"),
                patch.object(v1.smart_router, "pick_model", new=AsyncMock(return_value=("gemini-3.6-flash", "sticky", 0))),
                patch.object(v1.smart_router, "record_success"),
                patch.object(v1.key_rotator, "get_healthy_channels_for_model", side_effect=_channels_for),
                patch.object(v1.key_rotator, "mark_key_failure"),
                patch.object(v1.key_rotator, "mark_key_success"),
                patch.object(v1.key_rotator, "reserve_channel_quota", return_value="lease-5"),
                patch.object(v1.key_rotator, "commit_channel_quota"),
                patch.object(v1.key_rotator, "release_channel_quota"),
                patch.object(v1.hedged_racer, "race_first_chunk", new=AsyncMock(return_value=race_504)),
                patch.object(v1.telemetry_writer, "record_request_log"),
                patch.object(v1.telemetry_writer, "record_error_log", err_log),
            ):
                stack.enter_context(p)
            failover_mock = stack.enter_context(
                patch.object(v1.smart_router, "get_failover", return_value="gemini-3.5-flash-lite")
            )
            rec_fail = stack.enter_context(patch.object(v1.smart_router, "record_failure"))
            seq_stream = stack.enter_context(
                patch.object(v1.upstream_client, "send_stream_direct", new=AsyncMock(return_value=fb_stream))
            )
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                resp = await client.post(
                    "/v1/chat/completions",
                    headers={"x-mdd-pool": "vip"},
                    json={"model": "mdd-coder", "stream": True, "messages": [{"role": "user", "content": "hi"}]},
                )
                await resp.aread()

        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.headers.get("x-mdd-model"), "gemini-3.5-flash-lite")
        # Must NOT burn ch3 on congested gemini-3.6-flash; only sequential call is ch_fb
        seq_stream.assert_awaited_once()
        self.assertEqual(seq_stream.call_args[0][1]["id"], 99204)
        failover_mock.assert_called_once()
        rec_fail.assert_called_once_with("gemini-3.6-flash", 504)
        inv_sticky.assert_called_once_with("sess-5", "gemini-3.6-flash")
        # 504 inside hedged race must be normalized to TIMEOUT error_class
        timeout_calls = [c for c in err_log.call_args_list if c[0][2] == 504]
        self.assertEqual(len(timeout_calls), 1)
        self.assertEqual(timeout_calls[0].kwargs.get("error_class"), "TIMEOUT")

    async def test_11_model_budget_exhaustion_triggers_failover_before_global_budget(self):
        ch1 = {"id": 99201, "name": "gem-1", "type": 24}
        ch2 = {"id": 99202, "name": "gem-2", "type": 24}
        ch_fb = {"id": 99203, "name": "fb-1", "type": 24}
        attempted_channels: list[int] = []

        async def _non_stream(client, ch, payload, **kwargs):
            attempted_channels.append(ch["id"])
            if ch["id"] == 99201:
                await asyncio.sleep(0.05)
                raise httpx.ReadTimeout("")
            return b'{"choices":[{"message":{"content":"recovered"}}],"usage":{"prompt_tokens":3,"completion_tokens":2}}', 200

        def _channels_for(model, **kwargs):
            return [ch1, ch2] if model == "gemini-3.6-flash" else [ch_fb]

        from contextlib import ExitStack
        with ExitStack() as stack:
            for p in (
                patch.object(v1, "_REQUEST_BUDGET_NON_STREAM_SEC", 2.0),
                patch.object(v1, "_MODEL_BUDGET_NON_STREAM_SEC", 0.04),
                patch.object(v1, "_MIN_BUDGET_REMAINING_SEC", 0.02),
                patch.object(v1, "_authenticate_client_token", return_value=(True, "tok", "")),
                patch.object(v1.settings_store, "get_setting", return_value=False),
                patch.object(v1.session_engine, "derive_session_id", return_value="sess-6"),
                patch.object(v1.session_engine, "get_session_turn_count", return_value=0),
                patch.object(v1.session_engine, "get_sticky_affinity", return_value=(None, None)),
                patch.object(v1.session_engine, "check_loop_escalation", return_value=(False, None)),
                patch.object(v1.session_engine, "invalidate_session_sticky"),
                patch.object(v1.session_engine, "record_session_success"),
                patch.object(v1.smart_router, "pick_model", new=AsyncMock(return_value=("gemini-3.6-flash", "test", 0))),
                patch.object(v1.smart_router, "record_failure"),
                patch.object(v1.smart_router, "record_success"),
                patch.object(v1.key_rotator, "get_healthy_channels_for_model", side_effect=_channels_for),
                patch.object(v1.key_rotator, "mark_key_failure"),
                patch.object(v1.key_rotator, "mark_key_success"),
                patch.object(v1.key_rotator, "reserve_channel_quota", return_value="lease-6"),
                patch.object(v1.key_rotator, "commit_channel_quota"),
                patch.object(v1.key_rotator, "release_channel_quota"),
                patch.object(v1.upstream_client, "send_non_stream_direct", side_effect=_non_stream),
                patch.object(v1.telemetry_writer, "record_request_log"),
                patch.object(v1.telemetry_writer, "record_error_log"),
            ):
                stack.enter_context(p)
            failover_mock = stack.enter_context(
                patch.object(v1.smart_router, "get_failover", return_value="gemini-3.5-flash-lite")
            )
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                resp = await client.post(
                    "/v1/chat/completions",
                    json={"model": "mdd-auto", "stream": False, "messages": [{"role": "user", "content": "hi"}]},
                )

        self.assertEqual(resp.status_code, 200)
        # ch2 skipped because model budget expired, failing over cleanly to ch_fb
        self.assertEqual(attempted_channels, [99201, 99203])
        failover_mock.assert_called_once()


if __name__ == "__main__":
    unittest.main()
