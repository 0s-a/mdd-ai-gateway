"""
مسارات الـ API لبيانات الداشبورد والمختبر التفاعلي وإحصاءات المحرك الذكي
"""

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.core.telemetry import (
    get_live_metrics,
    test_model_chat,
    get_usage_analytics,
    get_model_detail,
    get_provider_detail,
)
from app.core import smart_router, metadata_loader

router = APIRouter(prefix="/api", tags=["Dashboard API"])


class PlaygroundRequest(BaseModel):
    model: str = "mdd-auto"
    message: str = "Hello"


@router.get("/status")
async def api_status(request: Request):
    """إرجاع كافة الإحصائيات اللحظية للبوابة والقنوات والنماذج"""
    client = request.app.state.http_client
    return await get_live_metrics(client)


@router.post("/playground")
async def api_playground(payload: PlaygroundRequest, request: Request):
    """إرسال طلب فحص مباشر للنموذج عبر البوابة"""
    client = request.app.state.http_client
    return await test_model_chat(client, payload.model, payload.message)


@router.get("/router-stats")
async def router_stats():
    """إحصاءات المحرك الذكي mdd-auto — آخر 24 ساعة"""
    return JSONResponse(smart_router.get_routing_stats())


@router.get("/usage")
async def api_usage(days: int = 7, date: str | None = None):
    """تحليلات الاستخدام عبر الفترة الزمنية (1 / 7 / 30 يوماً) أو ليوم محدد (YYYY-MM-DD)"""
    return JSONResponse(get_usage_analytics(days=days, date_str=date))


@router.get("/model-raw/{model_id:path}")
async def api_model_raw(model_id: str):
    """القسم 8: البيانات الخام الرسمية الكاملة (JSON) عند الطلب فقط"""
    raw = metadata_loader.get_model_raw_json(model_id)
    if raw is None:
        return JSONResponse(status_code=404, content={"error": "Raw metadata not found"})
    return JSONResponse({"id": model_id, "raw": raw})


@router.get("/model/{model_id:path}")
async def api_model_detail(model_id: str):
    """تفاصيل نموذج محدد: الميتاداتا الرسمية + الصحة الحية + القنوات + الاستخدام"""
    return JSONResponse(get_model_detail(model_id))


@router.get("/provider/{provider_name}")
async def api_provider_detail(provider_name: str, request: Request):
    """تفاصيل مزود محدد: الحصص + القنوات + النماذج + الأخطاء"""
    client = request.app.state.http_client
    return JSONResponse(await get_provider_detail(client, provider_name))
