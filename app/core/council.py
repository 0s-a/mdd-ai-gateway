"""
Hybrid mdd-council: Multi-Model Consensus for non-tool analytical/plan/review turns,
with automatic fast single-model pass-through when tool calling is active.
"""

import asyncio
import json
import logging

from app.core import execution, key_rotator, smart_router

log = logging.getLogger("council")

_COUNCIL_MODELS = (
    "gemini-4-hydrogen",
    "nvidia/nemotron-3.5-super-vl:free",
    "openai/gpt-oss-120b",
)


async def _query_member(
    client,
    model_id: str,
    payload: dict,
    *,
    est_tokens: int = 0,
    token_name: str = "mdd-council",
) -> tuple[str, str | None]:
    channels = key_rotator.get_healthy_channels_for_model(
        model_id, limit=1, pool_mode="background", est_tokens=est_tokens
    )
    if not channels:
        return model_id, None

    ch = channels[0]
    res = await execution.execute_non_stream_attempt(
        client,
        ch,
        model_id,
        payload,
        est_tokens=est_tokens,
        timeout=45.0,
        token_name=token_name,
        log_request=True,
        log_error=True,
        update_router_stats=True,
    )
    if res.ok:
        try:
            obj = json.loads(res.body)
            content = obj.get("choices", [{}])[0].get("message", {}).get("content")
            if content:
                return model_id, content
        except Exception:
            pass
    return model_id, None


def _single_perspective_response(model_id: str, text: str) -> tuple[bytes, str]:
    resp_obj = {
        "id": "chatcmpl-mdd-council",
        "object": "chat.completion",
        "model": model_id,
        "choices": [{"index": 0, "message": {"role": "assistant", "content": text}, "finish_reason": "stop"}],
    }
    return json.dumps(resp_obj, ensure_ascii=False).encode("utf-8"), model_id


async def run_hybrid_council(
    client,
    payload: dict,
    est_tokens: int,
    *,
    wants_json: bool = False,
    has_vision: bool = False,
    token_name: str = "mdd-council",
) -> tuple[bytes | None, str]:
    """
    Runs 2-3 diverse quota-eligible models in parallel for non-tool analytical turns and
    synthesizes a single consensus response via unified execution.
    Returns (json_bytes, synthesizer_model) or (None, dynamic_fallback).
    """
    eligible = [
        m
        for m in _COUNCIL_MODELS
        if smart_router.is_model_eligible(
            m,
            est_tokens=est_tokens,
            wants_json=wants_json,
            has_vision=has_vision,
            check_quota=True,
        )
    ][:3]

    if len(eligible) < 2:
        fb = smart_router.pick_healthy_fallback(
            wants_json=wants_json, has_vision=has_vision, est_tokens=est_tokens
        )
        return None, fb

    results = await asyncio.gather(
        *(_query_member(client, m, payload, est_tokens=est_tokens, token_name=token_name) for m in eligible)
    )
    valid = [(m, txt) for m, txt in results if txt]
    if not valid:
        fb = smart_router.pick_healthy_fallback(
            wants_json=wants_json, has_vision=has_vision, est_tokens=est_tokens
        )
        return None, fb

    if len(valid) == 1:
        return _single_perspective_response(*valid[0])

    perspectives = "\n\n".join(f"### Perspective ({m}):\n{txt}" for m, txt in valid)
    synth_est = max(64, len(perspectives) // 4 + 120)
    synth_model = smart_router.pick_synthesizer_model(est_tokens=synth_est)
    synth_ch = (
        key_rotator.get_healthy_channels_for_model(
            synth_model, limit=1, pool_mode="background", est_tokens=synth_est
        )
        if synth_model
        else []
    )
    if not synth_model or not synth_ch:
        return _single_perspective_response(*valid[0])

    synth_payload = {
        "model": synth_model,
        "stream": False,
        "temperature": 0.2,
        "messages": [
            {
                "role": "system",
                "content": (
                    "You are an expert technical synthesizer. Merge the best insights, "
                    "catch any contradictions or edge cases, and produce one clear, accurate final response."
                ),
            },
            {"role": "user", "content": perspectives},
        ],
    }
    synth_res = await execution.execute_non_stream_attempt(
        client,
        synth_ch[0],
        synth_model,
        synth_payload,
        est_tokens=synth_est,
        timeout=45.0,
        token_name=token_name,
        log_request=True,
        log_error=True,
        update_router_stats=True,
    )
    if synth_res.ok:
        log.info("[Council] Synthesized %d perspectives via %s", len(valid), synth_model)
        return synth_res.body, synth_model

    return _single_perspective_response(*valid[0])
