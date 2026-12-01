# Changelog

All notable changes to **MDD AI Gateway** will be documented in this file.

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
  - Views: **Overview**, **Channels**, **Models**, **Usage** (with custom date picker & metric toggle), **Logs & Traffic**, **Playground**, plus **Model Detail** (4-tab drill-down) and **Provider Detail** views.
- **Official Metadata Registry & Upstream Sync:**
  - `metadata_loader.py` extracting structured specs, capabilities, and per-model reference pricing into `models_registry.json`.
  - `scripts/sync_new_api.py` to synchronize vendors and models into New-API (`one-api.db`) safely with backup.
