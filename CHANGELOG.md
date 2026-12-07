# Changelog

All notable changes to **MDD AI Gateway** will be documented in this file.

## [3.0.0] - 2026-12-07

### Added
- **Standalone Direct-Upstream Architecture:** Removed dependency on external intermediate proxies (`:3030`); `mdd-ai-gateway` now routes directly to upstream providers via pooled `httpx.AsyncClient` and a self-contained SQLite WAL schema (`data/mdd_gateway.db`).
- **7 Supported Provider Families:** Google Gemini, Groq Cloud, OpenRouter, Cerebras Inference, NVIDIA NIM, Mistral AI, and Custom/Local OpenAI-compatible channels.
- **SSOT Catalog & Auto-Discovery (`app/core/data/ssot_catalog.json`, `app/core/discovery.py`):** Structured model specs (`context_window`, `max_output`, capabilities, pricing, provider constraints) synced via `scripts/sync_foundation.py`.
- **Surgical Per-`(Channel, Model)` Quota Tracker (`app/core/quota_tracker.py`):** Atomic capacity leasing (`reserve` -> `commit` / `release`), upstream header hydration, per-provider reset clocks (`America/Los_Angeles` / `UTC`), and `COOLDOWN_MINUTE` / `EXHAUSTED_DAILY` / `AUTH_ERROR` isolation states.
- **Adaptive Resilience & Smart Routing (`app/core/smart_router.py`, `session_engine.py`, `hedged_racer.py`, `adaptive_engine.py`, `context_optimizer.py`, `execution.py`):**
  - Role profiles: `mdd-auto`, `mdd-coder`, `mdd-architect`, `mdd-compact`, and `mdd-council`.
  - Staggered First-Chunk Hedged Racing for VIP streams, AIMD concurrency control, Thompson Sampling routing score, session sticky affinity + 3x LoopBreaker escalation, and automated context pruning.
  - Per-model timeout caps (`_MODEL_BUDGET_STREAM_SEC = 42s`, `_MODEL_BUDGET_NON_STREAM_SEC = 28s`), early failover on concurrent `503`/`504` congestion, and sticky-affinity invalidation on failure.
- **Structured Logging & End-to-End Request Tracing (`X-Request-ID`):**
  - Correlation across `logs`, `error_logs`, and `routing_log` exposed via `GET /api/trace/{request_id}`.
  - Server-side allowlisted log sorting, `mode=failover` filtering, provider filtering on `/api/errors` and `/api/routing-logs`, and configurable retention pruning.
- **Redesigned 8-Screen Control Plane Dashboard (`AR` / `EN`):**
  - Modular JS frontend (`i18n.js`, `formatters.js`, `api.js`, `app.js`) powering Overview, Activity, Providers & Quota Matrix, Models Catalog, Smart Router & Adaptive, Analytics, Playground (with direct Trace Drawer jump), and Settings.

### Changed
- Bumped `APP_VERSION` to `3.0.0` in `app/config.py`, `app/main.py`, and `/v1/health`.
- Consolidated 14 legacy templates into 8 canonical views while preserving backwards-compatible 200 route aliases (`/channels`, `/monitor`, `/traffic`, `/usage`, `/tokens`).
- Lowered default Circuit Breaker failure threshold (`cb_failure_threshold`) from `3` to `2` for faster isolation during upstream congestion waves.
- Normalized `504` / `ReadTimeout` error logging to `error_class = "TIMEOUT"` consistently across hedged racing, channel retries, SSE streaming, and non-stream execution.

### Removed
- Obsolete legacy UI partials (`monitor.html`, `provider_detail.html`, `model_detail.html`, `tokens.html`, `channels.html`, `traffic.html`, `usage.html`) and dead 3D map assets (`monitor3d.js`, `app/static/vendor/`, `app/static/img/`).

---

## [2.2.0] - 2026-12-02

### Added
- **Smart Router Engine (`mdd-auto`):**
  - 3-tier routing (Structure/Capabilities -> Live DB Quota -> Circuit Breaker + TTFT + Failover Chain).
  - Automatic detection for vision inputs (`vision`), tool calling (`tools`), structured JSON (`response_format`), Arabic prose (`allam-2-7b`), and context window limits.
  - Persistent SQLite routing decision log (`mdd_routing.db`).
- **Circuit Breaker & Live TTFT Tracking:**
  - Per-model state machine (`CLOSED` -> `OPEN` -> `HALF_OPEN`) with automatic cooldown and instant bypass.
  - Exponential Moving Average (EMA) Time-To-First-Token (`TTFT`) tracking on streaming and standard responses.
- **OpenAI-Compatible `/v1` API:**
  - `GET /v1/health`, `GET /v1/models` (with synthetic `mdd-auto`), `POST /v1/chat/completions` (streaming & non-streaming).
  - Automatic payload sanitization (`reasoning_content` removal, `max_tokens <= 16384` cap, and secret redaction for API keys).
- **Control Plane Dashboard (FastAPI + Alpine.js + TailwindCSS):**
  - Full bilingual support (**Arabic RTL / English LTR**) with Semi Design Dark theme.
  - Views: **Overview**, **Channels**, **Models**, **Usage**, **Logs & Traffic**, **Playground**, **Model Detail**, and **Provider Detail**.
- **Official Metadata Registry & Upstream Sync:**
  - `metadata_loader.py` and `scripts/sync_new_api.py` for v2 upstream synchronization.
