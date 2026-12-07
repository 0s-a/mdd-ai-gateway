"""
نقطة الدخول الرئيسية لتطبيق FastAPI لبوابة مدد AI
"""

import asyncio
from contextlib import asynccontextmanager
import httpx
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.config import STATIC_DIR
from app.core import canary_prober, quota_tracker
from app.core.database import init_db
from app.routers import api, pages, v1


@asynccontextmanager
async def lifespan(app: FastAPI):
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
    version="3.0.0-dev",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

app.include_router(v1.router)
app.include_router(api.router)
app.include_router(pages.router)
