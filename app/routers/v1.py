"""
نقاط النهاية القياسية المتوافقة مع OpenAI (/v1/models, /v1/chat/completions, /v1/health)
مع:
  - محرك التوجيه الذكي mdd-auto (3 مستويات)
  - Failover Chain التلقائي (حتى 2 محاولة)
  - توحيد المصادقة (MASTER_TOKEN دائماً)
  - تنقية الحمولة (sanitizer)
  - معالجة أخطاء البث الصحيحة
"""

import time
import logging

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse

from app.config import MASTER_TOKEN, NEW_API_BASE
from app.core.sanitizer import sanitize_chat_payload
from app.core import smart_router

log = logging.getLogger("v1_router")

router = APIRouter(prefix="/v1", tags=["OpenAI Compatible API"])

# النموذج الافتراضي النهائي إذا فشل كل شيء
_LAST_RESORT = "gemini-3.5-flash-lite"
MAX_FAILOVER_RETRIES = smart_router.MAX_FAILOVER_RETRIES

# معلومات النموذج الاصطناعي mdd-auto لإضافته لقائمة /v1/models
_MDD_AUTO_ENTRY = {
    "id": "mdd-auto",
    "object": "model",
    "created": 1700000000,
    "owned_by": "mdd-ai-gateway",
    "description": (
        "Smart router: automatically selects the best model based on "
        "context size, language, capabilities, and live quota."
    ),
}


def _upstream_headers() -> dict[str, str]:
    """استخدام المفتاح الرئيسي المعتمد، بغض النظر عن مفتاح العميل."""
    return {
        "Authorization": f"Bearer {MASTER_TOKEN}",
        "Content-Type": "application/json",
    }


# ─────────────────────── /v1/health ───────────────────────────────────────────

@router.get("/health")
async def health(request: Request):
    """فحص صحة البوابة مع قياس الزمن الفعلي للاتصال بالمحرك الخلفي."""
    client = request.app.state.http_client
    t0 = time.monotonic()
    upstream_ok = False
    latency_ms = 0.0
    try:
        resp = await client.get(
            f"{NEW_API_BASE}/models",
            headers={"Authorization": f"Bearer {MASTER_TOKEN}"},
            timeout=5.0,
        )
        upstream_ok = resp.status_code == 200
        latency_ms = round((time.monotonic() - t0) * 1000, 1)
    except Exception:
        latency_ms = round((time.monotonic() - t0) * 1000, 1)

    return JSONResponse({
        "status": "ok",
        "version": "2.2.0",
        "upstream": "online" if upstream_ok else "degraded",
        "upstream_latency_ms": latency_ms,
        "smart_router": "active",
    })


# ─────────────────────── /v1/models ───────────────────────────────────────────

@router.get("/models")
async def list_models(request: Request):
    """إرجاع قائمة النماذج + إدراج mdd-auto في المقدمة."""
    client = request.app.state.http_client
    try:
        resp = await client.get(
            f"{NEW_API_BASE}/models",
            headers={"Authorization": f"Bearer {MASTER_TOKEN}"},
            timeout=10.0,
        )
        if resp.status_code != 200:
            return Response(
                content=resp.content,
                status_code=resp.status_code,
                media_type="application/json",
                headers={"X-Madad-Gateway": "v2.2"},
            )

        data = resp.json()
        models_list: list = data.get("data", [])

        # أضف mdd-auto في أول القائمة إذا لم يكن موجوداً
        if not any(m.get("id") == "mdd-auto" for m in models_list):
            models_list.insert(0, _MDD_AUTO_ENTRY)
            data["data"] = models_list

        import json as _json
        return Response(
            content=_json.dumps(data, ensure_ascii=False),
            status_code=200,
            media_type="application/json",
            headers={"X-Madad-Gateway": "v2.2"},
        )
    except Exception as e:
        return JSONResponse(
            status_code=502,
            content={"error": {"message": f"Upstream gateway error: {e}", "type": "gateway_error"}},
        )


# ─────────────────────── helpers ──────────────────────────────────────────────

async def _resolve_model(
    payload: dict,
    client,
) -> tuple[dict, int]:
    """
    إذا كان النموذج mdd-auto → شغّل محرك التوجيه الذكي.
    يعيد (payload_with_resolved_model, routing_log_row_id).
    """
    if payload.get("model") != "mdd-auto":
        return payload, 0

    messages = payload.get("messages", [])
    has_tools = bool(payload.get("tools"))
    wants_json = bool(
        isinstance(payload.get("response_format"), dict)
        and payload["response_format"].get("type") in ("json_object", "json_schema")
    )

    model, reason, row_id = await smart_router.pick_model(
        messages=messages,
        has_tools=has_tools,
        wants_json=wants_json,
        http_client=client,
    )
    payload = {**payload, "model": model}
    log.info("[mdd-auto] resolved → %s | %s", model, reason)
    return payload, row_id


async def _send_non_stream(
    client,
    payload: dict,
    headers: dict,
    timeout: float = 120.0,
) -> tuple[bytes, int]:
    """إرسال طلب عادي وإعادة (body_bytes, status_code)."""
    resp = await client.post(
        f"{NEW_API_BASE}/chat/completions",
        json=payload,
        headers=headers,
        timeout=timeout,
    )
    return resp.content, resp.status_code


async def _send_stream(
    client,
    payload: dict,
    headers: dict,
    timeout: float = 120.0,
):
    """يبني طلب بث ويعيد الكائن المفتوح لقراءته."""
    req = client.build_request(
        "POST",
        f"{NEW_API_BASE}/chat/completions",
        json=payload,
        headers=headers,
        timeout=timeout,
    )
    return await client.send(req, stream=True)


def _should_failover(status_code: int) -> bool:
    return status_code in (429, 502, 503, 504)


# ─────────────────────── /v1/chat/completions ─────────────────────────────────

@router.post("/chat/completions")
async def chat_completions(request: Request):
    """
    معالج المحادثة الكامل:
      1. تنقية الحمولة
      2. حل mdd-auto → نموذج حقيقي
      3. إرسال (عادي أو stream)
      4. Failover تلقائي حتى MAX_FAILOVER_RETRIES مرة
    """
    try:
        raw_payload = await request.json()
    except Exception:
        return JSONResponse(
            status_code=400,
            content={"error": {"message": "Invalid JSON body", "type": "invalid_request_error"}},
        )

    clean_payload = sanitize_chat_payload(raw_payload)
    client = request.app.state.http_client
    headers = _upstream_headers()
    is_stream = bool(clean_payload.get("stream"))

    # ── حل النموذج (mdd-auto أو ثابت) ───────────────────────────────────────
    original_model = clean_payload.get("model", "mdd-auto")
    clean_payload, row_id = await _resolve_model(clean_payload, client)
    current_model = clean_payload["model"]

    # ── Failover Loop ─────────────────────────────────────────────────────────
    for attempt in range(MAX_FAILOVER_RETRIES + 1):
        if attempt > 0:
            fallback = smart_router.get_failover(current_model)
            if not fallback:
                fallback = _LAST_RESORT
            log.warning(
                "[Failover] attempt %d: %s → %s", attempt, current_model, fallback
            )
            if row_id:
                smart_router.update_routing_outcome(row_id, "failover")
            current_model = fallback
            clean_payload = {**clean_payload, "model": current_model}

        t_req = time.monotonic()

        # ── Streaming ────────────────────────────────────────────────────────
        if is_stream:
            try:
                upstream_resp = await _send_stream(client, clean_payload, headers)
            except Exception as e:
                smart_router.record_failure(current_model, 502)
                if attempt < MAX_FAILOVER_RETRIES:
                    continue
                return JSONResponse(
                    status_code=502,
                    content={"error": {"message": f"Connection failed: {e}", "type": "gateway_error"}},
                )

            if _should_failover(upstream_resp.status_code):
                smart_router.record_failure(current_model, upstream_resp.status_code)
                if attempt < MAX_FAILOVER_RETRIES:
                    await upstream_resp.aread()
                    await upstream_resp.aclose()
                    log.warning(
                        "[Failover] stream got %d from %s", upstream_resp.status_code, current_model
                    )
                    continue

            if upstream_resp.status_code != 200:
                err_body = await upstream_resp.aread()
                await upstream_resp.aclose()
                if row_id:
                    smart_router.update_routing_outcome(row_id, "error")
                return Response(
                    content=err_body,
                    status_code=upstream_resp.status_code,
                    media_type="application/json",
                    headers={"X-Madad-Gateway": "v2.2"},
                )

            if row_id:
                smart_router.update_routing_outcome(row_id, "success")

            async def event_stream():
                first_chunk_recorded = False
                try:
                    async for chunk in upstream_resp.aiter_bytes():
                        if not first_chunk_recorded:
                            ttft_ms = (time.monotonic() - t_req) * 1000.0
                            smart_router.record_success(current_model, ttft_ms)
                            first_chunk_recorded = True
                        yield chunk
                except Exception:
                    if not first_chunk_recorded:
                        smart_router.record_failure(current_model, 502)
                finally:
                    if not first_chunk_recorded:
                        smart_router.record_success(
                            current_model, (time.monotonic() - t_req) * 1000.0
                        )
                    await upstream_resp.aclose()

            return StreamingResponse(
                event_stream(),
                media_type="text/event-stream",
                headers={
                    "Cache-Control": "no-cache",
                    "Connection": "keep-alive",
                    "X-Accel-Buffering": "no",
                    "X-Madad-Gateway": "v2.2",
                    "X-Madad-Model": current_model,
                    "X-Madad-Original-Model": original_model,
                },
            )

        # ── Non-Streaming ─────────────────────────────────────────────────────
        try:
            body, status = await _send_non_stream(client, clean_payload, headers)
        except Exception as e:
            smart_router.record_failure(current_model, 502)
            if attempt < MAX_FAILOVER_RETRIES:
                continue
            return JSONResponse(
                status_code=502,
                content={"error": {"message": f"Connection failed: {e}", "type": "gateway_error"}},
            )

        if _should_failover(status):
            smart_router.record_failure(current_model, status)
            if attempt < MAX_FAILOVER_RETRIES:
                log.warning("[Failover] got %d from %s", status, current_model)
                continue

        if status == 200:
            smart_router.record_success(current_model, (time.monotonic() - t_req) * 1000.0)

        if row_id:
            outcome = "success" if status == 200 else "error"
            smart_router.update_routing_outcome(row_id, outcome)

        return Response(
            content=body,
            status_code=status,
            media_type="application/json",
            headers={
                "X-Madad-Gateway": "v2.2",
                "X-Madad-Model": current_model,
                "X-Madad-Original-Model": original_model,
            },
        )

    # لم ينجح أي محاولة
    if row_id:
        smart_router.update_routing_outcome(row_id, "all_failed")
    return JSONResponse(
        status_code=503,
        content={
            "error": {
                "message": f"All upstream models failed after {MAX_FAILOVER_RETRIES} retries",
                "type": "upstream_error",
                "model_attempted": current_model,
            }
        },
        headers={"X-Madad-Gateway": "v2.2"},
    )
