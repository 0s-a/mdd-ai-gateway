"""
Single Source of Truth (SSOT) for AI Providers.
Defines endpoints, auth schemes, quota scopes, timezone-aware reset windows,
live rate-limit header parsing, and upstream error taxonomy.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json
import re
from zoneinfo import ZoneInfo


@dataclass(frozen=True)
class ProviderSpec:
    type_id: int
    slug: str
    display_name: str
    default_base_url: str
    quota_scope: str          # "per_model" | "per_channel"
    reset_timezone: str       # IANA timezone name (e.g. "America/Los_Angeles", "UTC")
    models_endpoint: str = ""
    openai_models_endpoint: str = ""
    auth_key_endpoint: str = ""
    supports_auth_key_probe: bool = False
    max_tokens_cap: int | None = None


PROVIDERS: dict[int, ProviderSpec] = {
    24: ProviderSpec(
        type_id=24,
        slug="google_gemini",
        display_name="Google Gemini",
        default_base_url="https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
        quota_scope="per_model",
        reset_timezone="America/Los_Angeles",
        models_endpoint="https://generativelanguage.googleapis.com/v1beta/models?pageSize=200",
        openai_models_endpoint="https://generativelanguage.googleapis.com/v1beta/openai/models",
        supports_auth_key_probe=False,
    ),
    1: ProviderSpec(
        type_id=1,
        slug="groq",
        display_name="Groq Cloud",
        default_base_url="https://api.groq.com/openai/v1/chat/completions",
        quota_scope="per_model",
        reset_timezone="UTC",
        models_endpoint="https://api.groq.com/openai/v1/models",
        supports_auth_key_probe=False,
        max_tokens_cap=8192,
    ),
    20: ProviderSpec(
        type_id=20,
        slug="openrouter",
        display_name="OpenRouter",
        default_base_url="https://openrouter.ai/api/v1/chat/completions",
        quota_scope="per_channel",
        reset_timezone="UTC",
        models_endpoint="https://openrouter.ai/api/v1/models",
        auth_key_endpoint="https://openrouter.ai/api/v1/auth/key",
        supports_auth_key_probe=True,
    ),
    25: ProviderSpec(
        type_id=25,
        slug="cerebras",
        display_name="Cerebras Inference",
        default_base_url="https://api.cerebras.ai/v1/chat/completions",
        quota_scope="per_model",
        reset_timezone="UTC",
    ),
    26: ProviderSpec(
        type_id=26,
        slug="nvidia_nim",
        display_name="NVIDIA NIM",
        default_base_url="https://integrate.api.nvidia.com/v1/chat/completions",
        quota_scope="per_model",
        reset_timezone="UTC",
    ),
    27: ProviderSpec(
        type_id=27,
        slug="mistral",
        display_name="Mistral AI",
        default_base_url="https://api.mistral.ai/v1/chat/completions",
        quota_scope="per_model",
        reset_timezone="UTC",
    ),
    99: ProviderSpec(
        type_id=99,
        slug="custom",
        display_name="Custom / Local",
        default_base_url="http://localhost:11434/v1/chat/completions",
        quota_scope="per_channel",
        reset_timezone="UTC",
    ),
}

PROVIDER_ENDPOINTS: dict[int, str] = {pid: spec.default_base_url for pid, spec in PROVIDERS.items()}
PROVIDER_NAMES: dict[int, str] = {pid: spec.display_name for pid, spec in PROVIDERS.items()}


def get_provider(type_id: int | None) -> ProviderSpec | None:
    if type_id is None:
        return None
    return PROVIDERS.get(int(type_id))


def get_provider_name(type_id: int | None) -> str:
    spec = get_provider(type_id)
    if spec:
        return spec.display_name
    return f"Provider #{type_id}"


def get_upstream_url(channel: dict) -> str:
    custom = (channel.get("base_url") or "").strip()
    if custom:
        if custom.endswith("/chat/completions"):
            return custom
        return custom.rstrip("/") + "/chat/completions"
    ctype = channel.get("type")
    spec = get_provider(ctype)
    if not spec:
        raise ValueError(f"Unsupported channel type: {ctype}")
    return spec.default_base_url


def build_upstream_headers(channel: dict) -> dict[str, str]:
    headers = {
        "Authorization": f"Bearer {channel['key']}",
        "Content-Type": "application/json",
    }
    if channel.get("type") == 20:
        headers["HTTP-Referer"] = "https://github.com/0s-a/mdd-ai-gateway"
        headers["X-Title"] = "MDD AI Gateway"
    return headers


def get_reset_window(reset_timezone: str = "UTC", now_utc: datetime | None = None) -> tuple[int, int, str]:
    """
    Returns (cycle_start_unix_ts, next_reset_unix_ts, countdown_hhmm)
    for midnight in the provider's IANA timezone (e.g. America/Los_Angeles for Google).
    """
    ref_utc = now_utc or datetime.now(timezone.utc)
    try:
        tz = ZoneInfo(reset_timezone or "UTC")
    except Exception:
        tz = ZoneInfo("UTC")

    local_now = ref_utc.astimezone(tz)
    cycle_start = local_now.replace(hour=0, minute=0, second=0, microsecond=0)
    next_reset = cycle_start + timedelta(days=1)
    rem_sec = max(0, int((next_reset - local_now).total_seconds()))
    hhmm = f"{rem_sec // 3600:02d}:{(rem_sec % 3600) // 60:02d}"
    return int(cycle_start.timestamp()), int(next_reset.timestamp()), hhmm


def get_provider_reset_window(type_id: int, now_utc: datetime | None = None) -> tuple[int, int, str]:
    spec = get_provider(type_id)
    tz_name = spec.reset_timezone if spec else "UTC"
    return get_reset_window(tz_name, now_utc=now_utc)


_DURATION_TOKEN_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(h|ms|m|s)")


def parse_duration_seconds(raw: str | None) -> float | None:
    """Parses Groq/HTTP duration strings like '1m26.4s', '12.342s', '547ms' into seconds."""
    if not raw:
        return None
    s = str(raw).strip().lower()
    if s.isdigit():
        return float(s)
    total = 0.0
    matched = False
    for num_str, unit in _DURATION_TOKEN_RE.findall(s):
        matched = True
        val = float(num_str)
        if unit == "h":
            total += val * 3600.0
        elif unit == "m":
            total += val * 60.0
        elif unit == "s":
            total += val
        elif unit == "ms":
            total += val / 1000.0
    return round(total, 3) if matched else None


def parse_rate_limit_headers(provider_type: int, headers) -> dict:
    """
    Extracts normalized live rate-limit metadata from upstream HTTP response headers.
    Note: On Groq, x-ratelimit-*-requests corresponds to RPD and x-ratelimit-*-tokens to TPM.
    """
    if not headers:
        return {}
    lower = {str(k).lower(): str(v).strip() for k, v in headers.items()}
    out: dict = {}

    def _to_int(key: str) -> int | None:
        v = lower.get(key)
        if v is None:
            return None
        try:
            return int(float(v))
        except ValueError:
            return None

    retry_after = parse_duration_seconds(lower.get("retry-after"))
    if retry_after is not None:
        out["retry_after_sec"] = retry_after

    lim_req = _to_int("x-ratelimit-limit-requests")
    rem_req = _to_int("x-ratelimit-remaining-requests")
    lim_tok = _to_int("x-ratelimit-limit-tokens")
    rem_tok = _to_int("x-ratelimit-remaining-tokens")
    rst_req = parse_duration_seconds(lower.get("x-ratelimit-reset-requests"))
    rst_tok = parse_duration_seconds(lower.get("x-ratelimit-reset-tokens"))

    if provider_type == 1:
        # Groq headers report daily requests and per-minute tokens
        if lim_req is not None:
            out["rpd_limit"] = lim_req
        if rem_req is not None:
            out["remaining_rpd"] = rem_req
        if lim_tok is not None:
            out["tpm_limit"] = lim_tok
        if rem_tok is not None:
            out["remaining_tpm"] = rem_tok
    else:
        if lim_req is not None:
            out["rpm_limit"] = lim_req
        if rem_req is not None:
            out["remaining_rpm"] = rem_req
        if lim_tok is not None:
            out["tpm_limit"] = lim_tok
        if rem_tok is not None:
            out["remaining_tpm"] = rem_tok

    if rst_req is not None:
        out["reset_requests_sec"] = rst_req
    if rst_tok is not None:
        out["reset_tokens_sec"] = rst_tok

    return out


_RE_GEMINI_LIMIT = re.compile(r"metric:\s*([^,\s]+).*?limit:\s*(\d+)", re.IGNORECASE | re.DOTALL)
_RE_GROQ_LIMIT = re.compile(
    r"on\s+(?:input tokens per minute \(ITPM\)|output tokens per minute \(OTPM\)|tokens per minute \(TPM\)|requests per day \(RPD\)|requests per minute \(RPM\)):\s*Limit\s+(\d+)",
    re.IGNORECASE,
)


def classify_upstream_error(provider_type: int, status_code: int, body: bytes | str) -> dict:
    """
    Classifies an upstream error response into a deterministic taxonomy with extracted quota facts.
    Returns dict: {error_class, metric, limit_value, summary}.
    """
    if isinstance(body, bytes):
        text = body.decode("utf-8", errors="ignore")
    else:
        text = str(body or "")

    summary = text.strip()
    try:
        parsed = json.loads(text)
        if isinstance(parsed, list) and parsed and isinstance(parsed[0], dict):
            parsed = parsed[0]
        if isinstance(parsed, dict):
            err = parsed.get("error")
            if isinstance(err, dict):
                raw_meta = (err.get("metadata") or {}).get("raw") if isinstance(err.get("metadata"), dict) else ""
                summary = f"{err.get('message', '')} {raw_meta}".strip() or summary
    except Exception:
        pass

    low = summary.lower()

    if status_code in (401, 403):
        return {"error_class": "AUTH_FAILED", "metric": None, "limit_value": None, "summary": summary[:300]}

    if status_code == 404 or "no longer available" in low or "unavailable for free" in low:
        return {"error_class": "DEPRECATED_MODEL", "metric": None, "limit_value": None, "summary": summary[:300]}

    if status_code == 400:
        if "requires a non-empty 'tools' array" in low:
            return {"error_class": "REQUIRES_TOOLS", "metric": None, "limit_value": None, "summary": summary[:300]}
        return {"error_class": "BAD_REQUEST", "metric": None, "limit_value": None, "summary": summary[:300]}

    if status_code == 413 or "request too large" in low:
        metric = None
        limit_val = None
        if "itpm" in low:
            metric = "itpm"
        elif "otpm" in low:
            metric = "otpm"
        elif "tpm" in low:
            metric = "tpm"
        m = _RE_GROQ_LIMIT.search(summary)
        if m:
            limit_val = int(m.group(1))
        return {"error_class": "PAYLOAD_TOO_LARGE", "metric": metric, "limit_value": limit_val, "summary": summary[:300]}

    if status_code == 429:
        # Check Groq explicit limit errors (ITPM/OTPM/TPM)
        m_groq = _RE_GROQ_LIMIT.search(summary)
        if m_groq:
            limit_val = int(m_groq.group(1))
            metric = "otpm" if "otpm" in low else ("itpm" if "itpm" in low else ("rpd" if "rpd" in low else "tpm"))
            if "request too large" in low or "expected output tokens exceed" in low:
                return {"error_class": "PAYLOAD_TOO_LARGE", "metric": metric, "limit_value": limit_val, "summary": summary[:300]}
            err_cls = "DAILY_EXHAUSTED" if metric == "rpd" else "MINUTE_LIMIT"
            return {"error_class": err_cls, "metric": metric, "limit_value": limit_val, "summary": summary[:300]}

        # Check Gemini explicit quota metric
        m_gem = _RE_GEMINI_LIMIT.search(summary)
        if m_gem:
            metric_raw, limit_str = m_gem.group(1), m_gem.group(2)
            limit_val = int(limit_str)
            metric = "rpd" if "requests" in metric_raw and "per day" in low else ("tpm" if "token" in metric_raw else "rpd")
            if limit_val == 0:
                return {"error_class": "QUOTA_ZERO", "metric": metric, "limit_value": 0, "summary": summary[:300]}
            err_cls = "DAILY_EXHAUSTED" if ("per day" in low or metric == "rpd") else "MINUTE_LIMIT"
            return {"error_class": err_cls, "metric": metric, "limit_value": limit_val, "summary": summary[:300]}

        # Check OpenRouter shared pool vs daily key limit
        if "upstream_provider_shared_pool" in low or "temporarily rate-limited upstream" in low:
            return {"error_class": "UPSTREAM_CONGESTION", "metric": "shared_pool", "limit_value": None, "summary": summary[:300]}
        if "free-models-per-day" in low or "openrouter_free_tier_daily" in low:
            return {"error_class": "DAILY_EXHAUSTED", "metric": "rpd", "limit_value": 50, "summary": summary[:300]}

        return {"error_class": "MINUTE_LIMIT", "metric": None, "limit_value": None, "summary": summary[:300]}

    if status_code in (503, 529) or "high demand" in low or "overloaded" in low:
        return {"error_class": "UPSTREAM_CONGESTION", "metric": None, "limit_value": None, "summary": summary[:300]}

    return {"error_class": "UPSTREAM_ERROR", "metric": None, "limit_value": None, "summary": summary[:300]}
