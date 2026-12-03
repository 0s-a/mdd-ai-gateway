"""
Direct Upstream Client for Google Gemini, Groq Cloud, and OpenRouter.
Translates/adapts OpenAI-compatible payloads per provider and dispatches
directly using rotated channel keys without New-API in the middle.
"""

from collections import OrderedDict
from copy import deepcopy
import json
import time
import httpx

from app.core.database import get_connection

_THOUGHT_SIG_CACHE_MAX = 2048
_THOUGHT_SIG_TTL_SEC = 7 * 86400
_thought_sig_cache: OrderedDict[str, str] = OrderedDict()
_SKIP_THOUGHT_SIG = "skip_thought_signature_validator"
_last_tsig_prune: float = 0.0


def cache_thought_signature(tool_call_id: str, signature: str) -> None:
    """Stores a Gemini thought_signature in RAM LRU + persistent SQLite."""
    global _last_tsig_prune
    if not tool_call_id or not signature:
        return
    if tool_call_id in _thought_sig_cache:
        _thought_sig_cache.move_to_end(tool_call_id)
    _thought_sig_cache[tool_call_id] = signature
    while len(_thought_sig_cache) > _THOUGHT_SIG_CACHE_MAX:
        _thought_sig_cache.popitem(last=False)

    now_ts = int(time.time())
    try:
        conn = get_connection()
        conn.execute(
            "INSERT OR REPLACE INTO thought_signatures (tool_call_id, signature, created_at) VALUES (?, ?, ?)",
            (tool_call_id, signature, now_ts),
        )
        if time.monotonic() - _last_tsig_prune > 3600:
            conn.execute("DELETE FROM thought_signatures WHERE created_at < ?", (now_ts - _THOUGHT_SIG_TTL_SEC,))
            _last_tsig_prune = time.monotonic()
        conn.commit()
        conn.close()
    except Exception:
        pass


def get_cached_thought_signature(tool_call_id: str) -> str | None:
    if not tool_call_id:
        return None
    sig = _thought_sig_cache.get(tool_call_id)
    if sig:
        _thought_sig_cache.move_to_end(tool_call_id)
        return sig
    try:
        conn = get_connection()
        row = conn.execute(
            "SELECT signature FROM thought_signatures WHERE tool_call_id = ?",
            (tool_call_id,),
        ).fetchone()
        conn.close()
        if row and row[0]:
            sig = row[0]
            _thought_sig_cache[tool_call_id] = sig
            while len(_thought_sig_cache) > _THOUGHT_SIG_CACHE_MAX:
                _thought_sig_cache.popitem(last=False)
            return sig
    except Exception:
        pass
    return None


def extract_thought_signatures_from_obj(obj: dict) -> None:
    """Extracts extra_content.google.thought_signature from a non-stream or SSE JSON chunk."""
    if not isinstance(obj, dict):
        return
    for choice in obj.get("choices") or ():
        if not isinstance(choice, dict):
            continue
        for container_key in ("message", "delta"):
            container = choice.get(container_key)
            if not isinstance(container, dict):
                continue
            for tc in container.get("tool_calls") or ():
                if not isinstance(tc, dict):
                    continue
                tc_id = tc.get("id")
                sig = (
                    (tc.get("extra_content") or {})
                    .get("google", {})
                    .get("thought_signature")
                )
                if tc_id and sig:
                    cache_thought_signature(tc_id, sig)


def extract_thought_signatures_from_body(body: bytes) -> None:
    try:
        extract_thought_signatures_from_obj(json.loads(body))
    except Exception:
        pass

PROVIDER_ENDPOINTS = {
    24: "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
    1:  "https://api.groq.com/openai/v1/chat/completions",
    20: "https://openrouter.ai/api/v1/chat/completions",
    25: "https://api.cerebras.ai/v1/chat/completions",
    26: "https://integrate.api.nvidia.com/v1/chat/completions",
    27: "https://api.mistral.ai/v1/chat/completions",
    99: "http://localhost:11434/v1/chat/completions",  # Custom / Local OpenAI-compatible
}

_GEMINI_UNSUPPORTED_FIELDS = (
    "frequency_penalty",
    "presence_penalty",
    "logit_bias",
    "logprobs",
    "top_logprobs",
    "user",
    "seed",
    "stream_options",
)


def get_upstream_url(channel: dict) -> str:
    custom = (channel.get("base_url") or "").strip()
    if custom:
        if custom.endswith("/chat/completions"):
            return custom
        return custom.rstrip("/") + "/chat/completions"
    url = PROVIDER_ENDPOINTS.get(channel.get("type"))
    if not url:
        raise ValueError(f"Unsupported channel type: {channel.get('type')}")
    return url


def build_upstream_headers(channel: dict) -> dict[str, str]:
    headers = {
        "Authorization": f"Bearer {channel['key']}",
        "Content-Type": "application/json",
    }
    if channel.get("type") == 20:
        headers["HTTP-Referer"] = "https://github.com/0s-a/mdd-ai-gateway"
        headers["X-Title"] = "MDD AI Gateway"
    return headers


def _normalize_tool_calls_for_provider(messages: list, channel_type: int) -> None:
    """Ensures Gemini receives thought_signature on assistant tool_calls, and strips it for other providers."""
    for msg in messages:
        if not isinstance(msg, dict) or msg.get("role") != "assistant":
            continue
        tool_calls = msg.get("tool_calls")
        if not isinstance(tool_calls, list):
            continue
        for tc in tool_calls:
            if not isinstance(tc, dict):
                continue
            if channel_type == 24:
                extra = tc.get("extra_content")
                google_extra = extra.get("google") if isinstance(extra, dict) else None
                has_sig = isinstance(google_extra, dict) and bool(google_extra.get("thought_signature"))
                if not has_sig:
                    sig = get_cached_thought_signature(tc.get("id", "")) or _SKIP_THOUGHT_SIG
                    if not isinstance(extra, dict):
                        extra = {}
                        tc["extra_content"] = extra
                    if not isinstance(extra.get("google"), dict):
                        extra["google"] = {}
                    extra["google"]["thought_signature"] = sig
            else:
                tc.pop("extra_content", None)


def adapt_payload_for_provider(payload: dict, channel_type: int) -> dict:
    """Strips or adjusts provider-incompatible OpenAI fields."""
    adapted = deepcopy(payload)

    if isinstance(adapted.get("messages"), list):
        _normalize_tool_calls_for_provider(adapted["messages"], channel_type)

    if channel_type == 24:
        # Google Gemini OpenAI endpoint rejects several OpenAI-specific fields
        for field in _GEMINI_UNSUPPORTED_FIELDS:
            adapted.pop(field, None)
        # Gemini OpenAI endpoint prefers reasoning_effort over max_completion_tokens in some models
        if "max_completion_tokens" in adapted and "max_tokens" not in adapted:
            adapted["max_tokens"] = adapted.pop("max_completion_tokens")
    elif channel_type == 1:
        # Groq supports stream_options for usage in streaming
        if adapted.get("stream") and "stream_options" not in adapted:
            adapted["stream_options"] = {"include_usage": True}
        # Groq max_tokens safety cap for OSS models
        if isinstance(adapted.get("max_tokens"), int) and adapted["max_tokens"] > 8192:
            adapted["max_tokens"] = 8192

    return adapted


async def send_non_stream_direct(
    client: httpx.AsyncClient,
    channel: dict,
    payload: dict,
    timeout: float = 25.0,
) -> tuple[bytes, int]:
    url = get_upstream_url(channel)
    headers = build_upstream_headers(channel)
    body = adapt_payload_for_provider(payload, channel["type"])
    resp = await client.post(url, json=body, headers=headers, timeout=timeout)
    return resp.content, resp.status_code


async def send_stream_direct(
    client: httpx.AsyncClient,
    channel: dict,
    payload: dict,
    timeout: float = 90.0,
) -> httpx.Response:
    url = get_upstream_url(channel)
    headers = build_upstream_headers(channel)
    body = adapt_payload_for_provider(payload, channel["type"])
    req = client.build_request("POST", url, json=body, headers=headers, timeout=timeout)
    return await client.send(req, stream=True)
