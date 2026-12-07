# MDD AI Gateway (`mdd-ai-gateway`)

**v3.0.0** — A standalone, direct-upstream **OpenAI-compatible AI Gateway**, adaptive multi-provider router (`mdd-auto` & role profiles), surgical quota tracker, and bilingual **AR/EN Control Plane** built with **FastAPI**, **Uvicorn**, **SQLite WAL**, **Alpine.js**, and **Tailwind CSS**.

---

## Key Capabilities

- **Standalone Direct-Upstream Engine (No Middleman Proxy):**
  - Connects directly to upstream providers over a pooled `httpx.AsyncClient` without requiring New-API or any intermediate proxy server.
  - Supports **Google Gemini** (`per_model`), **Groq Cloud** (`per_model`), **OpenRouter** (`per_channel`), **Cerebras Inference**, **NVIDIA NIM**, **Mistral AI**, and **Custom/Local** endpoints.
- **Smart Router & Role Profiles ([`smart_router.py`](app/core/smart_router.py)):**
  - Virtual profiles exposed via `/v1/models`: `mdd-auto` (plus alias `auto`), `mdd-coder`, `mdd-architect`, `mdd-compact`, and `mdd-council`.
  - **SSOT Capability & Context Matching:** Evaluates `tools`, `vision` (`image_url`), `json_mode` (`response_format`), Arabic ratio, and estimated prompt tokens against [`ssot_catalog.json`](app/core/data/ssot_catalog.json).
  - **Per-Model Budget & Early Failover ([`v1.py`](app/routers/v1.py)):** Enforces per-model timeout caps inside the request budget, triggers immediate failover on concurrent `503`/`504` congestion, and invalidates failing sticky affinities.
  - **Resilience Primitives:** Per-model Circuit Breaker (`CLOSED` / `OPEN` / `HALF_OPEN`), Thompson Sampling + EMA TTFT tracking, Staggered First-Chunk Hedged Racing ([`hedged_racer.py`](app/core/hedged_racer.py)), Session Sticky Affinity + 3x LoopBreaker ([`session_engine.py`](app/core/session_engine.py)), and AIMD concurrency control ([`adaptive_engine.py`](app/core/adaptive_engine.py)).
- **Surgical Per-`(Channel, Model)` Quota Tracker ([`quota_tracker.py`](app/core/quota_tracker.py)):**
  - In-flight token/request reservations (`lease` -> `commit` / `release`), upstream header synchronization (`x-ratelimit-*`), automatic provider-timezone daily resets (`America/Los_Angeles` for Gemini, `UTC` for others), and temporary/daily isolation states (`OK`, `COOLDOWN_MINUTE`, `EXHAUSTED_DAILY`, `AUTH_ERROR`).
- **Observability & Request Tracing:**
  - Every request gets a propagated `X-Request-ID` linking `routing_log`, `logs`, and `error_logs` via `GET /api/trace/{request_id}`.
  - Unified non-stream execution ([`execution.py`](app/core/execution.py)), SSE normalization & thought-signature caching ([`stream_normalizer.py`](app/core/stream_normalizer.py)), secret redaction ([`sanitizer.py`](app/core/sanitizer.py)), and response caching.
- **8-Screen Bilingual Control Plane (Arabic RTL / English LTR):**
  - `/` **Overview** · `/activity` **Activity (Requests / Errors / Routing)** · `/providers` **Providers & Quota Matrix** · `/models` **Models Catalog & Drawer** · `/routing` **Smart Router & Adaptive Engine** · `/analytics` **Usage & Savings** · `/playground` **Live Chat & Trace Playground** · `/settings` **Tokens & Gateway Tuning**.

---

## Architecture Overview

```text
  Clients (OpenCode / n8n / OpenAI SDK / cURL)
                     │
                     ▼  http://localhost:7171/v1
        ┌─────────────────────────────────────────────┐
        │         MDD AI Gateway (FastAPI :7171)       │
        │  Request-ID · Context Optimizer · Sanitizer  │
        │  Smart Router · Session Engine · Council     │
        │  Hedged Racer · AIMD · Surgical QuotaTracker │
        └──────┬───────────────┬──────────────┬────────┘
               │               │              │
               ▼               ▼              ▼
        Google Gemini     Groq Cloud     OpenRouter / Others
```

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and [docs/FOUNDATION_INVENTORY.md](docs/FOUNDATION_INVENTORY.md) for deep architectural and catalog documentation.

---

## Quickstart

### 1. Clone & Setup Virtual Environment
```bash
git clone https://github.com/0s-a/mdd-ai-gateway.git
cd mdd-ai-gateway
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

### 2. Configure Environment
```bash
cp .env.example .env
# Optionally adjust MDD_PORT (default 7171), MDD_HOST, and MDD_LOG_LEVEL
```

### 3. Run
```bash
.venv/bin/python run.py
```
- **Dashboard:** `http://localhost:7171`
- **OpenAI API Base URL:** `http://localhost:7171/v1`
- **Health Check:** `GET http://localhost:7171/v1/health`

---

## Project Layout

```text
mdd-ai-gateway/
├── app/
│   ├── config.py             # Environment config & APP_VERSION
│   ├── main.py               # FastAPI lifespan, canary prober, X-Request-ID middleware
│   ├── core/                 # Router, quota_tracker, discovery, session_engine, telemetry, DB
│   │   └── data/ssot_catalog.json
│   ├── routers/              # /v1 (OpenAI API), /api/* (Control Plane JSON API), HTML pages
│   ├── static/js/            # Modular frontend (i18n.js, formatters.js, api.js, app.js)
│   └── templates/            # base.html + 8 canonical view partials
├── docs/                     # Architecture & foundation inventory docs
├── scripts/                  # sync_foundation.py, migrate_from_newapi.py, sync_opencode.py
├── tests/                    # Automated unit & API contract test suite
├── DESIGN_SYSTEM.md          # Control Plane UI tokens & conventions
├── CHANGELOG.md              # Release history
└── run.py                    # Uvicorn entry point
```

---

## Running Tests

```bash
PYTHONPATH=. .venv/bin/python -m unittest discover -s tests -v
```

---

## License

Released under the [MIT License](LICENSE).
