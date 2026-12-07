"""
نقطة الدخول الرئيسية لتطبيق FastAPI لبوابة مدد AI
"""

import asyncio
from contextlib import asynccontextmanager
import httpx
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.config import APP_VERSION, LOG_LEVEL, STATIC_DIR
from app.core import canary_prober, logging_setup, quota_tracker, settings_store, telemetry_writer
from app.core.database import init_db
from app.routers import api, pages, v1

logging_setup.configure_logging(LOG_LEVEL)


async def _auto_prune_loop():
    """Periodically enforces DB retention settings in the background."""
    while True:
        try:
            await asyncio.sleep(6 * 3600)
            l_days = int(settings_store.get_setting("log_retention_days") or 30)
            e_days = int(settings_store.get_setting("error_retention_days") or 14)
            await asyncio.to_thread(telemetry_writer.prune_old_records, log_days=l_days, error_days=e_days)
        except asyncio.CancelledError:
            raise
        except Exception:
            await asyncio.sleep(600)


@asynccontextmanager
async def lifespan(app: FastAPI):
    logging_setup.configure_logging(LOG_LEVEL)
    init_db()
    quota_tracker.hydrate_from_db(force=True)
    app.state.http_client = httpx.AsyncClient(
        limits=httpx.Limits(
            max_connections=100,
            max_keepalive_connections=30,
            keepalive_expiry=30.0,
        ),
        timeout=httpx.Timeout(90.0, connect=10.0),
    )
    canary_task = asyncio.create_task(canary_prober.canary_loop(app))
    prune_task = asyncio.create_task(_auto_prune_loop())
    try:
        yield
    finally:
        for bg in (canary_task, prune_task):
            bg.cancel()
            try:
                await bg
            except asyncio.CancelledError:
                pass
        await app.state.http_client.aclose()


app = FastAPI(
    title="MDD AI Gateway Control Plane",
    version=APP_VERSION,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def request_id_middleware(request: Request, call_next):
    req_id = logging_setup.sanitize_request_id(request.headers.get("x-request-id"))
    token = logging_setup.set_request_id(req_id)
    request.state.request_id = req_id
    try:
        response = await call_next(request)
    finally:
        logging_setup.reset_request_id(token)
    response.headers["X-Request-ID"] = req_id
    return response

app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

app.include_router(v1.router)
app.include_router(api.router)
app.include_router(pages.router)
