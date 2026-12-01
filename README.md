# MDD AI Gateway (`mdd-ai-gateway`)

An OpenAI-compatible AI Gateway, intelligent multi-provider router (`mdd-auto`), and bilingual Control Plane dashboard built with **FastAPI**, **Uvicorn**, **Alpine.js**, and **Tailwind CSS**.

---

## Key Features

- **Smart Router (`mdd-auto`):**
  - **Tier 1 (Structure & Capabilities):** Detects `tools`, `vision` (`image_url`), `json_mode` (`response_format`), context window size, and Arabic language ratio.
  - **Tier 2 (Live Quota Awareness):** Reads real-time TPM/RPM usage from the database before routing to avoid rate-limit errors.
  - **Tier 3 (Resilience):** Per-model **Circuit Breaker** (`CLOSED` / `OPEN` / `HALF_OPEN`), **EMA TTFT** latency tracking, and automatic **Failover Chain**.
- **OpenAI-Compatible `/v1` API:**
  - Drop-in replacement for coding agents (e.g., **OpenCode**, Cursor) and automation tools (e.g., **n8n**).
  - Built-in **Sanitizer** stripping unsupported `reasoning_content`, clamping `max_tokens <= 16384`, and redacting leaked API key patterns before upstream transmission.
- **Bilingual Control Plane (AR / EN):**
  - **Overview:** Live capacity, token savings, hourly flow, and `mdd-auto` Circuit Breaker & TTFT monitor.
  - **Channels:** Provider-grouped quotas (RPD, RPM, Live TPM) with sortable, filterable account tables.
  - **Models:** Sortable catalog with numeric `T/s` speed, daily limits, minute caps, and 4-tab **Model Detail** drill-down.
  - **Usage:** Multi-day & single-date (`YYYY-MM-DD`) analytics with per-model reference cost savings.
  - **Logs & Traffic / Playground:** Live request & error inspector with interactive testing.

---

## Architecture

```text
  Clients (OpenCode / n8n / OpenAI SDK)
                 │
                 ▼  http://localhost:7171/v1
        ┌─────────────────┐
        │ MDD AI Gateway  │  (Sanitizer + Secret Redaction)
        │  FastAPI :7171  │  (mdd-auto + Circuit Breaker + TTFT)
        └────────┬────────┘
                 │
                 ▼
       Upstream Engine (:3030)
   (Google Gemini / Groq / OpenRouter)
```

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
# Edit .env with your upstream URL, MASTER_TOKEN, and DB paths
```

### 3. Run
```bash
.venv/bin/python run.py
```
- Dashboard: `http://localhost:7171`
- OpenAI API Base URL: `http://localhost:7171/v1`
- Health Check: `GET http://localhost:7171/v1/health`

---

## License

Released under the [MIT License](LICENSE).
