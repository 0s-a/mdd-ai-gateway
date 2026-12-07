"""
Playground Model Runner backed by unified execution, quota leasing, and smart routing.
"""

import json

import httpx

from app.core import execution, key_rotator, logging_setup, smart_router

_PLAYGROUND_ALIASES: dict[str, str] = {"auto": "mdd-auto"}


async def test_model_chat(client: httpx.AsyncClient, model: str, user_message: str) -> dict:
    """Direct Playground test using smart_router, key_rotator quota gates, and unified execution."""
    req_id = logging_setup.get_request_id() or ""
    messages = [{"role": "user", "content": user_message}]
    req_model = _PLAYGROUND_ALIASES.get(model, model)
    resolved_model = req_model
    row_id = 0

    if req_model in smart_router.VIRTUAL_PROFILES:
        resolved_model, _, row_id = await smart_router.pick_model(
            messages=messages,
            has_tools=False,
            http_client=client,
            requested_profile=req_model,
        )

    est_tokens = max(32, len(user_message) // 4 + 16)
    channels = key_rotator.get_healthy_channels_for_model(
        resolved_model, limit=1, est_tokens=est_tokens
    ) or key_rotator.get_channels_for_model(resolved_model, est_tokens=est_tokens)
    if not channels:
        if row_id:
            smart_router.update_routing_outcome(row_id, "error")
        return {
            "success": False,
            "latency_ms": 0,
            "error": f"No active channels for {resolved_model}",
            "request_id": req_id,
            "requested_model": req_model,
            "resolved_model": resolved_model,
        }

    ch = channels[0]
    payload = {
        "model": resolved_model,
        "messages": messages,
        "max_tokens": min(200, key_rotator.get_model_output_cap(ch, resolved_model) or 200),
        "temperature": 0.3,
    }
    res = await execution.execute_non_stream_attempt(
        client,
        ch,
        resolved_model,
        payload,
        est_tokens=est_tokens,
        timeout=20.0,
        token_name="Playground",
        log_request=True,
        log_error=True,
        update_router_stats=True,
    )
    elapsed_ms = round(res.elapsed_sec * 1000, 1)
    if not res.ok:
        if row_id:
            smart_router.update_routing_outcome(row_id, "error")
        return {
            "success": False,
            "status_code": res.status_code,
            "latency_ms": elapsed_ms,
            "error": res.body.decode("utf-8", errors="ignore"),
            "request_id": req_id,
            "requested_model": req_model,
            "resolved_model": resolved_model,
            "channel_id": ch["id"],
            "channel_name": ch["name"],
        }

    if row_id:
        smart_router.update_routing_outcome(row_id, "success")
    try:
        res_json = json.loads(res.body)
    except Exception:
        res_json = {}
    choice = (res_json.get("choices") or [{}])[0].get("message", {})
    usage = res_json.get("usage", {})
    p_toks = int(usage.get("prompt_tokens") or res.prompt_tokens or 0)
    c_toks = int(usage.get("completion_tokens") or res.completion_tokens or 0)
    return {
        "success": True,
        "latency_ms": elapsed_ms,
        "model": res_json.get("model", resolved_model),
        "reply": choice.get("content", "(No content)"),
        "prompt_tokens": p_toks,
        "completion_tokens": c_toks,
        "total_tokens": usage.get("total_tokens", p_toks + c_toks),
        "request_id": req_id,
        "requested_model": req_model,
        "resolved_model": resolved_model,
        "channel_id": ch["id"],
        "channel_name": ch["name"],
    }
