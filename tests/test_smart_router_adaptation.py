import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

from app.core import database, discovery, key_rotator, quota_tracker, settings_store, smart_router, upstream_client
from app.main import app


class TestSmartRouterAndPerModelAdaptation(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self._db_path = Path(self._tmpdir.name) / "router_test.db"
        self._db_patch = patch.object(database, "MDD_DB_PATH", self._db_path)
        self._db_patch.start()
        database._wal_initialized_paths.clear()
        settings_store._CACHE = None
        key_rotator.invalidate_cache()
        quota_tracker.clear_memory_state()
        quota_tracker._hydrated_db_path = None
        smart_router._health_registry.clear()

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
                (1, "[OR #1]", 20, "sk-or-v1-rt1", "r1", "or1", "or1", "per_channel", "UTC", now_ts),
                (2, "[Groq #1]", 1, "gsk_rt2", "r2", "gr1", "gr1", "per_model", "UTC", now_ts),
                (3, "[Gem #1]", 24, "AQ.Ab8rt3", "r3", "gm1", "gm1", "per_model", "America/Los_Angeles", now_ts),
            ],
        )
        conn.commit()
        conn.close()
        discovery.seed_foundation_from_ssot()
        quota_tracker.hydrate_from_db(force=True)
        key_rotator.invalidate_cache()

    def tearDown(self):
        smart_router._health_registry.clear()
        key_rotator.invalidate_cache()
        quota_tracker.clear_memory_state()
        quota_tracker._hydrated_db_path = None
        settings_store._CACHE = None
        self._db_patch.stop()
        self._tmpdir.cleanup()

    async def test_01_tools_never_route_to_qwen_or_allam_and_architect_avoids_38(self):
        model, _, _ = await smart_router.pick_model(
            messages=[{"role": "user", "content": "Call a tool"}],
            has_tools=True,
        )
        self.assertNotIn(model, {"qwen/qwen3.8-27b", "allam-2-7b"})
        self.assertIn("qwen/qwen3.8-27b", smart_router._SHORT_CHAT_POOL)
        self.assertNotIn("qwen/qwen3.8-27b", smart_router.TOOL_CAPABLE_MODELS)

        arch_model, _, _ = await smart_router.pick_model(
            messages=[{"role": "user", "content": "Design microservices architecture"}],
            has_tools=True,
            requested_profile="mdd-architect",
        )
        self.assertEqual(arch_model, "gemini-4-hydrogen")
        self.assertNotEqual(arch_model, "gemini-3.8-flash")

    async def test_02_quota_aware_selection_skips_exhausted_models(self):
        # Exhaust gemini-4-hydrogen and gemini-3.6-flash on channel 3
        for m in ("gemini-4-hydrogen", "gemini-3.6-flash"):
            quota_tracker.record_error(
                3,
                24,
                m,
                429,
                body=b'{"error":{"message":"Quota exceeded for metric: requests_per_day, limit: 20"}}',
                quota_scope="per_model",
            )

        # Pick architect -> skips exhausted 4-hydrogen and 3.6-flash automatically
        m_arch, _, _ = await smart_router.pick_model(
            messages=[{"role": "user", "content": "Plan phase 4"}],
            has_tools=True,
            requested_profile="mdd-architect",
        )
        self.assertNotIn(m_arch, {"gemini-4-hydrogen", "gemini-3.6-flash"})
        self.assertEqual(m_arch, "gemini-3.5-flash")

        # Sticky model incompatible with tools (allam-2-7b) must be bypassed!
        m_sticky, _, _ = await smart_router.pick_model(
            messages=[{"role": "user", "content": "Use read tool"}],
            has_tools=True,
            sticky_model="allam-2-7b",
        )
        self.assertNotEqual(m_sticky, "allam-2-7b")

    async def test_03_arabic_json_and_large_context_routing(self):
        m_ar, _, _ = await smart_router.pick_model(
            messages=[{"role": "user", "content": "مرحباً كيف حالك أجب بصيغة JSON فقط"}],
            has_tools=False,
            wants_json=True,
        )
        self.assertEqual(m_ar, "allam-2-7b")

        # Failover for wants_json must exclude supports_json=False models like nemotron-3-ultra
        fb_json = smart_router.get_failover("qwen/qwen3.8-27b", wants_json=True, est_tokens=1000)
        self.assertNotIn(fb_json, {"nvidia/nemotron-3-ultra-550b-a55b:free", "nvidia/nemotron-3.5-lightning:free"})

    def test_04_per_model_payload_adaptations_reasoning_and_json(self):
        # Reasoning model with response_format and tiny max_tokens=48 -> bumped to 512
        adapted_oss = upstream_client.adapt_payload_for_provider(
            {
                "model": "openai/gpt-oss-120b",
                "messages": [{"role": "user", "content": "Return json"}],
                "response_format": {"type": "json_object"},
                "max_tokens": 48,
            },
            1,
        )
        self.assertEqual(adapted_oss["max_tokens"], 512)

        # Model without supports_json strips response_format and injects JSON system instruction
        adapted_ultra = upstream_client.adapt_payload_for_provider(
            {
                "model": "nvidia/nemotron-3-ultra-550b-a55b:free",
                "messages": [{"role": "user", "content": "Give object"}],
                "response_format": {"type": "json_object"},
            },
            20,
        )
        self.assertNotIn("response_format", adapted_ultra)
        self.assertEqual(adapted_ultra["messages"][0]["role"], "system")
        self.assertIn("JSON", adapted_ultra["messages"][0]["content"])

    async def test_05_settings_safety_ratio_and_ui_routes(self):
        app.state.http_client = httpx.AsyncClient()
        try:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                r_set = await client.put("/api/settings", json={"quota_safety_ratio": 0.75})
                self.assertEqual(r_set.status_code, 200)
                self.assertEqual(r_set.json()["settings"]["quota_safety_ratio"], 0.75)
                self.assertEqual(quota_tracker.get_safety_ratio(), 0.75)

                r_ch = await client.get("/channels")
                self.assertEqual(r_ch.status_code, 200)
                self.assertIn(b"controlPlane('providers'", r_ch.content)
                self.assertIn(b"filteredQuotaMatrixRows()", r_ch.content)
        finally:
            await app.state.http_client.aclose()

    def test_06_sync_opencode_prunes_quarantined_and_adds_dart_lsp(self):
        from scripts.sync_opencode import sync_config_dict

        cfg = {
            "provider": {
                "mdd-gateway": {
                    "options": {"baseURL": "http://localhost:7171/v1"},
                    "models": {"gemini-3.8-flash": {"name": "Old"}, "google/gemma-4-31b-it:free": {"name": "Old2"}},
                }
            }
        }
        updated, stats = sync_config_dict(
            cfg,
            gateway_models=[{"id": "mdd-auto"}, {"id": "mdd-coder"}, {"id": "gemini-4-hydrogen"}],
            catalog_rows=[{"id": "gemini-4-hydrogen", "display_name": "Gemini 4 Hydrogen", "provider": "Google Gemini", "endpoint_kind": "chat", "context_window": 1048576, "max_output_tokens": 65536, "status": "active"}],
        )
        models = updated["provider"]["mdd-gateway"]["models"]
        self.assertNotIn("gemini-3.8-flash", models)
        self.assertNotIn("google/gemma-4-31b-it:free", models)
        self.assertIn("mdd-auto", models)
        self.assertIn("gemini-4-hydrogen", models)
        self.assertEqual(models["gemini-4-hydrogen"]["limit"]["output"], 16384)
        self.assertIn("dart", updated["lsp"])
        self.assertIn("gemini-3.8-flash", stats["removed"])


if __name__ == "__main__":
    unittest.main()
