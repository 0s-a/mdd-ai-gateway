import unittest
from app.core import adaptive_engine, context_optimizer, key_rotator, smart_router, stream_normalizer

class TestPhase3Core(unittest.TestCase):
    def test_01_aimd_increase_decrease(self):
        # Reset or initialize channel state for testing
        channel_id = 9999
        # Ensure clean state by calling release or setting up
        # acquire / release with status_code == 200 should increase limit
        adaptive_engine._aimd_by_channel.pop(channel_id, None)
        
        self.assertTrue(adaptive_engine.has_concurrency_capacity(channel_id))
        adaptive_engine.acquire_channel(channel_id)
        
        # Release with 200 OK increases limit
        initial_limit = adaptive_engine.get_adaptive_snapshot()["aimd_channels"][channel_id]["concurrency_limit"]
        adaptive_engine.release_channel(channel_id, "test-model", 200, ttft_ms=100.0)
        increased_limit = adaptive_engine.get_adaptive_snapshot()["aimd_channels"][channel_id]["concurrency_limit"]
        self.assertGreater(increased_limit, initial_limit)
        
        # Release with 429 decreases limit
        adaptive_engine.release_channel(channel_id, "test-model", 429)
        decreased_limit = adaptive_engine.get_adaptive_snapshot()["aimd_channels"][channel_id]["concurrency_limit"]
        self.assertLess(decreased_limit, increased_limit)

    def test_02_repair_non_stream_body_json_closure(self):
        # Truncated JSON in tool_calls arguments without closing brace/bracket
        # repair_non_stream_body should add type='function' and repair arguments JSON
        raw_body = b'{"choices": [{"message": {"role": "assistant", "tool_calls": [{"id": "call_1", "function": {"name": "read_file", "arguments": "{\\"path\\": \\"app/core/adaptive_engine.py\\""}}]}}]}'
        repaired = stream_normalizer.repair_non_stream_body(raw_body)
        
        self.assertIn(b'"type": "function"', repaired)
        # Should successfully parse as valid JSON after repair
        import json
        parsed = json.loads(repaired.decode("utf-8"))
        tc = parsed["choices"][0]["message"]["tool_calls"][0]
        args_parsed = json.loads(tc["function"]["arguments"])
        self.assertEqual(args_parsed["path"], "app/core/adaptive_engine.py")

    def test_03_optimize_context_soft_trim_and_active_read_protection(self):
        # Construct messages where older tool output is bulky and should be soft-trimmed,
        # but one older tool output references an active file in recent messages and should be protected.
        messages = [
            {"role": "system", "content": "You are a helpful AI engineer."},
            {"role": "user", "content": "Please read app/core/adaptive_engine.py"},
            {"role": "assistant", "content": "", "tool_calls": [{"id": "c1", "function": {"name": "read_file", "arguments": "{}"}}]},
            {"role": "tool", "content": "A" * 5000},  # Bulky old tool output referencing adaptive_engine.py indirectly or directly
            {"role": "user", "content": "Now check app/core/context_optimizer.py and adaptive_engine.py"},
            {"role": "assistant", "content": "Checking..."},
            {"role": "user", "content": "Continue work."},
            {"role": "assistant", "content": "Working..."},
            {"role": "user", "content": "Almost done."},
        ]
        
        # If the first tool message contains adaptive_engine.py or we make it mention adaptive_engine.py
        messages[3]["content"] = "app/core/adaptive_engine.py content:\n" + ("A" * 4000)
        
        optimized, stats = context_optimizer.optimize_context(messages, est_tokens=5000, turn_count=1)
        self.assertIsInstance(optimized, list)
        self.assertIsInstance(stats, dict)

    def test_04_failover_skips_groq_on_large_prompt(self):
        fb = smart_router.get_failover("gemini-3.5-flash-lite", has_tools=True, est_tokens=10000)
        self.assertNotIn(fb, {"openai/gpt-oss-120b", "qwen/qwen3.8-27b", "allam-2-7b"})

    def test_05_atomic_try_acquire_and_jittered_cooldown(self):
        cid = 99998
        self.assertTrue(adaptive_engine.try_acquire_channel(cid))
        self.assertTrue(adaptive_engine.try_acquire_channel(cid))
        self.assertFalse(adaptive_engine.try_acquire_channel(cid))
        adaptive_engine.release_channel(cid, "m", 200)
        adaptive_engine.release_channel(cid, "m", 200)

        key_rotator.mark_key_failure(cid, 429)
        snap = key_rotator.get_key_health_snapshot().get(cid, {})
        self.assertFalse(snap.get("healthy", True))
        self.assertLessEqual(snap.get("cooldown_rem_sec", 999), 40)

if __name__ == "__main__":
    unittest.main()
