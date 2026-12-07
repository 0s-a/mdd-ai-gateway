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
from app.core import canary_prober, logging_setup, quota_tracker
from app.core.database import init_db
from app.routers import api, pages, v1

logging_setup.configure_logging(LOG_LEVEL)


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
    try:
        yield
    finally:
        canary_task.cancel()
        try:
            await canary_task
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
