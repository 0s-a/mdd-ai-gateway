"""
Hybrid mdd-council: Multi-Model Consensus for non-tool analytical/plan/review turns,
with automatic fast single-model pass-through when tool calling is active.
"""

import asyncio
import json
import logging

from app.core import key_rotator, smart_router, upstream_client

log = logging.getLogger("council")

_COUNCIL_MODELS = (
    "gemini-3.8-flash",
    "nvidia/nemotron-3-ultra-550b-a55b:free",
    "openai/gpt-oss-120b",
)


async def _query_member(client, model_id: str, payload: dict) -> tuple[str, str | None]:
    channels = key_rotator.get_healthy_channels_for_model(model_id, limit=1, pool_mode="background")
    if not channels:
        return model_id, None
    ch = channels[0]
    member_payload = {**payload, "model": model_id, "stream": False}
    try:
        body, status = await upstream_client.send_non_stream_direct(client, ch, member_payload, timeout=45.0)
        if status == 200:
            obj = json.loads(body)
            content = obj.get("choices", [{}])[0].get("message", {}).get("content")
            if content:
                key_rotator.mark_key_success(ch["id"])
                return model_id, content
        else:
            key_rotator.mark_key_failure(ch["id"], status)
    except Exception:
        key_rotator.mark_key_failure(ch["id"], 502)
    return model_id, None


async def run_hybrid_council(client, payload: dict, est_tokens: int) -> tuple[bytes | None, str]:
    """
    Runs 2-3 diverse models in parallel for non-tool analytical turns and synthesizes
    a single consensus response. Returns (json_bytes, synthesizer_model) or (None, fallback).
    """
    eligible = [
        m for m in _COUNCIL_MODELS
        if smart_router.is_model_available(m) and (m != "openai/gpt-oss-120b" or est_tokens < 5500)
    ][:3]
    if len(eligible) < 2:
        return None, "gemini-3.8-flash"

    results = await asyncio.gather(*(_query_member(client, m, payload) for m in eligible))
    valid = [(m, txt) for m, txt in results if txt]
    if not valid:
        return None, "gemini-3.8-flash"

    if len(valid) == 1:
        m, txt = valid[0]
        resp_obj = {
            "id": "chatcmpl-mdd-council",
            "object": "chat.completion",
            "model": m,
            "choices": [{"index": 0, "message": {"role": "assistant", "content": txt}, "finish_reason": "stop"}],
        }
        return json.dumps(resp_obj, ensure_ascii=False).encode("utf-8"), m

    # Synthesize via gemini-3.5-flash
    synth_model = "gemini-3.5-flash" if smart_router.is_model_available("gemini-3.5-flash") else "gemini-3.5-flash-lite"
    synth_ch = key_rotator.get_healthy_channels_for_model(synth_model, limit=1, pool_mode="background")
    if not synth_ch:
        m, txt = valid[0]
        resp_obj = {
            "id": "chatcmpl-mdd-council",
            "object": "chat.completion",
            "model": m,
            "choices": [{"index": 0, "message": {"role": "assistant", "content": txt}, "finish_reason": "stop"}],
        }
        return json.dumps(resp_obj, ensure_ascii=False).encode("utf-8"), m

    perspectives = "\n\n".join(f"### Perspective ({m}):\n{txt}" for m, txt in valid)
    synth_payload = {
        "model": synth_model,
        "stream": False,
        "temperature": 0.2,
        "messages": [
            {
                "role": "system",
                "content": "You are an expert technical synthesizer. Merge the best insights, catch any contradictions or edge cases, and produce one clear, accurate final response.",
            },
            {"role": "user", "content": perspectives},
        ],
    }
    try:
        body, status = await upstream_client.send_non_stream_direct(client, synth_ch[0], synth_payload, timeout=45.0)
        if status == 200:
            log.info("[Council] Synthesized %d perspectives via %s", len(valid), synth_model)
            return body, synth_model
    except Exception:
        pass
    return None, "gemini-3.8-flash"
