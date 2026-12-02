"""
Direct Upstream Client for Google Gemini, Groq Cloud, and OpenRouter.
Translates/adapts OpenAI-compatible payloads per provider and dispatches
directly using rotated channel keys without New-API in the middle.
"""

from copy import deepcopy
import httpx

PROVIDER_ENDPOINTS = {
    24: "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
    1:  "https://api.groq.com/openai/v1/chat/completions",
    20: "https://openrouter.ai/api/v1/chat/completions",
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


def adapt_payload_for_provider(payload: dict, channel_type: int) -> dict:
    """Strips or adjusts provider-incompatible OpenAI fields."""
    adapted = deepcopy(payload)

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
    timeout: float = 90.0,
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
