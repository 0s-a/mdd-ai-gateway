"""
مسارات صفحات الواجهة (Frontend Pages Router)
"""

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from app.config import TEMPLATES_DIR

router = APIRouter(tags=["Pages"])
templates = Jinja2Templates(directory=TEMPLATES_DIR)


def _render(request: Request, view: str, initial_tab: str = ""):
    return templates.TemplateResponse(
        request=request,
        name="base.html",
        context={"initial_view": view, "initial_tab": initial_tab},
    )


@router.get("/", response_class=HTMLResponse)
@router.get("/dashboard", response_class=HTMLResponse)
async def index(request: Request):
    return _render(request, "overview")


@router.get("/overview", response_class=HTMLResponse)
async def overview_page(request: Request):
    return _render(request, "overview")


@router.get("/activity", response_class=HTMLResponse)
async def activity_page(request: Request):
    return _render(request, "activity")


@router.get("/providers", response_class=HTMLResponse)
async def providers_page(request: Request):
    return _render(request, "providers")


@router.get("/models", response_class=HTMLResponse)
async def models_page(request: Request):
    return _render(request, "models")


@router.get("/routing", response_class=HTMLResponse)
async def routing_page(request: Request):
    return _render(request, "routing")


@router.get("/analytics", response_class=HTMLResponse)
async def analytics_page(request: Request):
    return _render(request, "analytics")


@router.get("/playground", response_class=HTMLResponse)
async def playground_page(request: Request):
    return _render(request, "playground")


@router.get("/settings", response_class=HTMLResponse)
async def settings_page(request: Request):
    return _render(request, "settings")


# Legacy aliases
@router.get("/channels", response_class=HTMLResponse)
async def channels_page(request: Request):
    return _render(request, "providers")


@router.get("/monitor", response_class=HTMLResponse)
async def monitor_page(request: Request):
    return _render(request, "overview")


@router.get("/traffic", response_class=HTMLResponse)
async def traffic_page(request: Request):
    return _render(request, "activity")


@router.get("/usage", response_class=HTMLResponse)
async def usage_page(request: Request):
    return _render(request, "analytics")


@router.get("/tokens", response_class=HTMLResponse)
async def tokens_page(request: Request):
    return _render(request, "settings", initial_tab="keys")
