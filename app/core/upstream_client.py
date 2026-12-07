"""
Direct Upstream Client for Google Gemini, Groq Cloud, and OpenRouter.
Translates/adapts OpenAI-compatible payloads per provider and dispatches
directly using rotated channel keys without New-API in the middle.
"""

import asyncio
from collections import OrderedDict
from copy import deepcopy
import json
import time
import httpx

from app.core import providers, registry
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

PROVIDER_ENDPOINTS = providers.PROVIDER_ENDPOINTS
get_upstream_url = providers.get_upstream_url
build_upstream_headers = providers.build_upstream_headers

_GEMINI_UNSUPPORTED_FIELDS = (
    "frequency_penalty",
    "presence_penalty",
    "logit_bias",
    "logprobs",
    "top_logprobs",
    "user",
    "seed",
)


def format_upstream_exception(exc: BaseException) -> str:
    """Formats an upstream exception ensuring class name is always present (avoids empty ReadTimeout strings)."""
    msg = str(exc).strip()
    cls = type(exc).__name__
    return f"{cls}: {msg}" if msg else cls


def exception_status_code(exc: BaseException) -> int:
    """Maps timeout exceptions to 504 Gateway Timeout and other transport errors to 502 Bad Gateway."""
    if isinstance(exc, (httpx.TimeoutException, asyncio.TimeoutError)):
        return 504
    return 502


def _build_timeout(timeout: float | httpx.Timeout) -> httpx.Timeout:
    if isinstance(timeout, httpx.Timeout):
        return timeout
    t = max(1.0, float(timeout))
    return httpx.Timeout(
        connect=min(8.0, t),
        read=t,
        write=min(15.0, t),
        pool=min(8.0, t),
    )


def _normalize_tool_calls_for_provider(messages: list, channel_type: int) -> None:
    """Ensures Gemini receives thought_signature on assistant tool_calls, and strips it for other providers."""
    if channel_type == 24 and messages:
        # Pop only dangling unanswered tool_calls or empty assistant/model turns;
        # preserve substantive assistant text by appending a minimal user continuation turn.
        while messages and isinstance(messages[-1], dict) and messages[-1].get("role") in ("assistant", "model"):
            last = messages[-1]
            content = last.get("content")
            is_empty = (
                content is None
                or (isinstance(content, str) and not content.strip())
                or (isinstance(content, list) and len(content) == 0)
            )
            if last.get("tool_calls") or is_empty:
                messages.pop()
            else:
                break
        if not messages:
            messages.append({"role": "user", "content": "Hello"})
        elif isinstance(messages[-1], dict) and messages[-1].get("role") in ("assistant", "model"):
            messages.append({"role": "user", "content": "Continue."})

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


def adapt_payload_for_provider(
    payload: dict,
    channel_type: int,
    max_output_cap: int | None = None,
    model_spec: dict | None = None,
) -> dict:
    """Strips/adjusts provider-incompatible fields and enforces per-model behavior & max_output_cap."""
    adapted = deepcopy(payload)
    spec = model_spec if model_spec is not None else registry.get_model(str(adapted.get("model", "")))

    if isinstance(adapted.get("messages"), list):
        _normalize_tool_calls_for_provider(adapted["messages"], channel_type)

    if channel_type == 24:
        # Google Gemini OpenAI endpoint rejects several OpenAI-specific fields
        for field in _GEMINI_UNSUPPORTED_FIELDS:
            adapted.pop(field, None)
        mct = adapted.pop("max_completion_tokens", None)
        if isinstance(mct, int) and mct > 0:
            cur_mt = adapted.get("max_tokens")
            adapted["max_tokens"] = min(int(cur_mt), mct) if isinstance(cur_mt, int) else mct
    elif channel_type == 1:
        if isinstance(adapted.get("max_tokens"), int) and adapted["max_tokens"] > 8192:
            adapted["max_tokens"] = 8192

    # Ensure streaming usage telemetry across Gemini (24), Groq (1), and OpenRouter (20)
    if channel_type in (24, 1, 20) and adapted.get("stream"):
        so = adapted.get("stream_options")
        adapted["stream_options"] = {**(so if isinstance(so, dict) else {}), "include_usage": True}

    # Per-model empirical safeguards from SSOT
    if spec:
        has_json_fmt = isinstance(adapted.get("response_format"), dict) and adapted["response_format"].get("type") in (
            "json_object",
            "json_schema",
        )
        # 1. Strip unsupported response_format and add concise JSON instruction instead of failing 400
        if has_json_fmt and not spec.get("supports_json", True):
            adapted.pop("response_format", None)
            msgs = adapted.get("messages")
            if isinstance(msgs, list):
                msgs.insert(0, {"role": "system", "content": "Respond strictly with valid JSON only."})

        # 2. Prevent thinking/reasoning models from exhausting small max_tokens before emitting JSON
        if has_json_fmt and spec.get("supports_reasoning"):
            cur_max = adapted.get("max_tokens")
            if isinstance(cur_max, int) and 0 < cur_max < 512:
                adapted["max_tokens"] = 512

    if max_output_cap and int(max_output_cap) > 0:
        cap = int(max_output_cap)
        if isinstance(adapted.get("max_tokens"), int):
            adapted["max_tokens"] = min(adapted["max_tokens"], cap)
        elif isinstance(adapted.get("max_completion_tokens"), int):
            adapted["max_completion_tokens"] = min(adapted["max_completion_tokens"], cap)
        else:
            adapted["max_tokens"] = cap

    return adapted


async def send_non_stream_direct(
    client: httpx.AsyncClient,
    channel: dict,
    payload: dict,
    timeout: float | httpx.Timeout = 25.0,
    max_output_cap: int | None = None,
    out_headers: dict | None = None,
) -> tuple[bytes, int]:
    url = get_upstream_url(channel)
    headers = build_upstream_headers(channel)
    body = adapt_payload_for_provider(payload, channel["type"], max_output_cap=max_output_cap)
    resp = await client.post(url, json=body, headers=headers, timeout=_build_timeout(timeout))
    if out_headers is not None:
        out_headers.update({k: v for k, v in resp.headers.items()})
    return resp.content, resp.status_code


async def send_non_stream_with_headers(
    client: httpx.AsyncClient,
    channel: dict,
    payload: dict,
    timeout: float | httpx.Timeout = 25.0,
    max_output_cap: int | None = None,
) -> tuple[bytes, int, dict]:
    hdrs: dict = {}
    body, status = await send_non_stream_direct(
        client,
        channel,
        payload,
        timeout=timeout,
        max_output_cap=max_output_cap,
        out_headers=hdrs,
    )
    return body, status, hdrs


async def send_stream_direct(
    client: httpx.AsyncClient,
    channel: dict,
    payload: dict,
    timeout: float | httpx.Timeout = 45.0,
    max_output_cap: int | None = None,
) -> httpx.Response:
    url = get_upstream_url(channel)
    headers = build_upstream_headers(channel)
    body = adapt_payload_for_provider(payload, channel["type"], max_output_cap=max_output_cap)
    req = client.build_request("POST", url, json=body, headers=headers, timeout=_build_timeout(timeout))
    return await client.send(req, stream=True)
