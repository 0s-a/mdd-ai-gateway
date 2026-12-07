"""
طبقة التنقية والتطهير للطلبات الواردة (Payload Sanitizer)
تضمن التوافق التام بين عملاء OpenAI (مثل OpenCode) ونماذج Google Gemini و Groq،
مع حجب تلقائي للمفاتيح السرية قبل إرسالها للمزودين الخارجيين.
"""

import re
from copy import deepcopy

from app.core import settings_store

_SECRET_PATTERNS = (
    re.compile(r"\bAIza[0-9A-Za-z\-_]{30,}\b"),
    re.compile(r"\bAQ\.[A-Za-z0-9_\-]{30,}\b"),
    re.compile(r"\bsk-(?:proj-|ant-|or-v1-)?[A-Za-z0-9_\-]{20,}\b"),
    re.compile(r"\bgsk_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
)


def _redact_secrets(text: str) -> str:
    for pat in _SECRET_PATTERNS:
        text = pat.sub("[REDACTED_SECRET]", text)
    return text


def sanitize_chat_payload(payload: dict) -> dict:
    """تنظيف حمولة الطلب من الحقول المتعارضة، حجب الأسرار، وضبط الحدود الآمنة."""
    clean = deepcopy(payload)

    messages = clean.get("messages")
    if isinstance(messages, list):
        sanitized_messages = []
        for msg in messages:
            if not isinstance(msg, dict):
                sanitized_messages.append(msg)
                continue
            m = dict(msg)
            # إزالة حقل reasoning_content الذي يرفضه Google Gemini في رسائل assistant
            if "reasoning_content" in m:
                m.pop("reasoning_content", None)
            if "reasoning" in m and m.get("role") == "assistant":
                m.pop("reasoning", None)

            # حجب المفاتيح السرية في النصوص قبل الإرسال
            if settings_store.get_setting("secret_redaction_enabled"):
                content = m.get("content")
                if isinstance(content, str):
                    m["content"] = _redact_secrets(content)
                elif isinstance(content, list):
                    new_parts = []
                    for part in content:
                        if isinstance(part, dict) and isinstance(part.get("text"), str):
                            p = dict(part)
                            p["text"] = _redact_secrets(p["text"])
                            new_parts.append(p)
                        else:
                            new_parts.append(part)
                    m["content"] = new_parts

            sanitized_messages.append(m)
        clean["messages"] = sanitized_messages

    # تقييد max_tokens لتفادي أخطاء تجاوز الحد (max_tokens <= 16384)
    max_toks = clean.get("max_tokens")
    if isinstance(max_toks, int) and max_toks > 16384:
        clean["max_tokens"] = 16384

    return clean
