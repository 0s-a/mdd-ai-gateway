# Architecture Reference — MDD AI Gateway v3.0

This document captures the standalone architecture of **MDD AI Gateway v3.0**, core request execution lifecycles, database design, Control Plane API contracts, and planned frontend evolution.

---

## 1. Request Lifecycle (`/v1/chat/completions`)

1. **Auth & Normalization (`app/routers/v1.py`, `app/core/sanitizer.py`):**
   - Assigns / propagates `X-Request-ID` via `request_id_middleware` (`app/main.py`).
   - Validates client bearer token (or uses local default token when open) and sanitizes outgoing payloads (strips unsupported fields, redacts accidental key leakage, caps `max_tokens`).
2. **Context Optimization & Session Affinity (`context_optimizer.py`, `session_engine.py`):**
   - Computes estimated tokens and prunes stale tool outputs beyond model/channel ITPM targets while preserving `tool_call_id` pairs.
   - Derives `session_id` to look up `sticky_model` / `sticky_channel_id` and checks `LoopBreaker` (3 identical tool calls escalate to `_ARCHITECT_POOL`).
3. **Model Selection (`smart_router.py`, `quota_tracker.py`):**
   - Resolves requested profile (`mdd-auto`, `mdd-coder`, `mdd-architect`, `mdd-compact`, `mdd-council`) or explicit model ID against `ssot_catalog.json`, live quota eligibility, and Circuit Breaker state (`CLOSED` / `OPEN` / `HALF_OPEN`), recording the decision in `routing_log`.
4. **Execution & Fast Failover (`hedged_racer.py`, `execution.py`, `key_rotator.py`):**
   - Enforces a total request budget (`120s` stream / `75s` non-stream) plus per-model caps (`42s` stream / `28s` non-stream on intermediate attempts) so one slow/congested model triggers `get_failover()` instead of exhausting the request budget.
   - For VIP streams with `>= 2` healthy channels, `hedged_racer.race_first_chunk()` launches a speculative backup after an adaptive TTFT deadline (`6s–10s`, 8% hedge budget). Concurrent `503`/`504` failures on 2+ channels bail out early to model failover.
   - All attempted channel calls reserve/commit quota leases cleanly, update AIMD concurrency (`adaptive_engine.py`), and log channel errors (`error_logs`) and completions (`logs`) linked by `request_id`.
   - When all tried channels for a model fail, `smart_router.record_failure()` increments towards `cb_failure_threshold` (default `2`) and `session_engine.invalidate_session_sticky()` prevents the next turn from sticking to the failed model.

---

## 2. Database Schema (`data/mdd_gateway.db`, SQLite WAL)

Managed by `app/core/database.py`:
- **`channels` & `channel_model_limits`:** Provider accounts (`type`, encrypted/stored keys, tier, `quota_scope`, `account_group`), plus per-`(channel_id, model_id)` verified RPD/RPM/ITPM/OTPM/TPM limits and entitlement proof.
- **`models_catalog`:** Single Source of Truth merged from `ssot_catalog.json` + discovery snapshots (`endpoint_kind`, `context_window`, `max_output`, JSON/tools/vision/reasoning flags, pricing, status).
- **`quota_runtime_state`:** Persistent per-`(channel_id, model_id)` state (`OK`, `COOLDOWN_MINUTE`, `EXHAUSTED_DAILY`, `AUTH_ERROR`), daily/minute reset timestamps, and last upstream error metadata.
- **`logs`, `error_logs`, `routing_log`:** Correlated telemetry tables queried via `request_id` (`GET /api/trace/{request_id}`).
- **`api_tokens`, `settings`, `thought_signatures`, `discovery_snapshots`:** Client gateway keys, runtime engine settings (`settings_store.py`), Gemini tool thought signatures, and upstream model discovery audits.

---

## 3. Control Plane API & Routes (`app/routers/api.py`, `app/routers/pages.py`)

### Page Routes (8 Canonical Views)
| Route | Partial Template | Purpose |
| :--- | :--- | :--- |
| `/` (alias: `/overview`) | `overview.html` | Health KPIs, alert banner, provider capacity strip, hourly chart, Smart Router snapshot |
| `/activity` (aliases: `/traffic`, `/logs`) | `activity.html` | Unified Requests (server-sorted), Errors (provider/code filtered), and Routing Decisions + CSV export |
| `/providers` (aliases: `/channels`, `/monitor`) | `providers.html` | Provider cards, active channel controls (Test/Reset/Edit/Delete), Channel Inspector & Quota Matrix |
| `/models` | `models.html` | Sortable catalog with live circuit state, TTFT, active/blocked channels, Model Drawer + cURL generator |
| `/routing` | `routing.html` | Smart Router policies, Circuit Breakers, Thompson Sampling posteriors, AIMD concurrency view |
| `/analytics` (alias: `/usage`) | `analytics.html` | Multi-day or single-date usage, cost savings vs reference pricing, per-model breakdown |
| `/playground` | `playground.html` | Interactive model testing returning `request_id` with instant Trace Drawer inspection |
| `/settings` (alias: `/tokens`) | `settings.html` | Client token management, dynamic gateway thresholds (`cb_failure_threshold`, TTLs), log pruning |

### Key JSON Endpoints
- `GET /api/status` — Aggregated telemetry, providers with `providers_meta` (`display_name`, `reset_timezone`, `reset_countdown`), `models_catalog` with live health, and `smart_router` snapshot.
- `GET /api/logs` — Paginated request telemetry with allowlisted sorting (`id`, `time`, `model`, `prompt_tokens`, `completion_tokens`, `latency_sec`, `ttft_ms`), `mode=failover|stream|standard|cache`, `provider`, `date`, and `q`.
- `GET /api/errors` / `DELETE /api/errors` — Paginated error logs filtered by `provider`, `code`, `date`, `q`.
- `GET /api/routing-logs` — Paginated Smart Router decisions filtered by `outcome`, `provider`, `date`, `q`.
- `GET /api/trace/{request_id}` — Correlated routing + error + request records for a single request ID.
- `GET /api/quotas/matrix`, `POST /api/quotas/sync`, `POST /api/quotas/reset-state` — Quota tracker matrix & manual/auto sync controls.

---

## 4. Future Evolution Roadmap

- **Frontend Stack Upgrade (Deferred):** The backend `/api/*` contracts are fully decoupled from Jinja2 templates. A future iteration can introduce a `frontend/` SPA (**React + TypeScript + Vite + Tailwind CSS + TanStack Query**) compiled into static assets served directly by FastAPI on `:7171` without runtime CDN dependencies.
