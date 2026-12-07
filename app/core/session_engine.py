"""
Session Engine: Sticky Model/Channel Affinity & Loop Detection (Cascade Escalation).
Preserves Prompt Prefix Caching across multi-turn agent loops and breaks doom loops.
"""

import hashlib
import json
import logging
import time
from collections import OrderedDict
from dataclasses import dataclass, field

from app.core import key_rotator, smart_router

log = logging.getLogger("session_engine")

_SESSION_TTL_SEC = 1800.0
_MAX_SESSIONS = 1024
_LOOP_REPEAT_THRESHOLD = 3


@dataclass
class _SessionState:
    model: str = ""
    channel_id: int | None = None
    last_seen: float = field(default_factory=time.monotonic)
    turn_count: int = 0
    recent_fingerprints: list[str] = field(default_factory=list)
    last_checkpoint_turn: int = 0


_sessions: OrderedDict[str, _SessionState] = OrderedDict()


def _extract_text_preview(content) -> str:
    if isinstance(content, str):
        return content[:256]
    if isinstance(content, list):
        parts = []
        for p in content:
            if isinstance(p, dict) and isinstance(p.get("text"), str):
                parts.append(p["text"])
        return "".join(parts)[:256]
    return ""


def derive_session_id(headers, messages: list[dict], token_name: str = "") -> str:
    """Derives a stable session ID from explicit header or (token + system + first user msg)."""
    if headers:
        explicit = (headers.get("x-mdd-session") or headers.get("x-session-id") or "").strip()
        if explicit:
            return explicit[:64]

    sys_preview = ""
    user_preview = ""
    for m in messages or ():
        if not isinstance(m, dict):
            continue
        role = m.get("role")
        if role == "system" and not sys_preview:
            sys_preview = _extract_text_preview(m.get("content"))
        elif role == "user" and not user_preview:
            user_preview = _extract_text_preview(m.get("content"))
        if sys_preview and user_preview:
            break

    raw = f"{token_name}|{sys_preview}|{user_preview}"
    return hashlib.sha256(raw.encode("utf-8", errors="ignore")).hexdigest()[:16]


def _get_or_create_session(session_id: str) -> _SessionState:
    now = time.monotonic()
    st = _sessions.get(session_id)
    if st and (now - st.last_seen) <= _SESSION_TTL_SEC:
        _sessions.move_to_end(session_id)
        st.last_seen = now
        return st
    st = _SessionState(last_seen=now)
    _sessions[session_id] = st
    while len(_sessions) > _MAX_SESSIONS:
        _sessions.popitem(last=False)
    return st


def get_sticky_affinity(session_id: str) -> tuple[str | None, int | None]:
    """Returns (model, channel_id) if both model and per-(channel, model) scope are healthy."""
    st = _sessions.get(session_id)
    if not st or (time.monotonic() - st.last_seen) > _SESSION_TTL_SEC:
        return None, None
    model = st.model if (st.model and smart_router.is_model_available(st.model)) else None
    cid = st.channel_id if (model and st.channel_id and key_rotator.is_key_healthy(st.channel_id, model_id=model)) else None
    return model, cid


def record_session_success(session_id: str, model: str, channel_id: int) -> None:
    st = _get_or_create_session(session_id)
    st.model = model
    st.channel_id = channel_id
    st.turn_count += 1


def invalidate_session_sticky(session_id: str, failed_model: str | None = None) -> None:
    """Clears sticky affinity after a model fails so the next turn re-routes freshly."""
    st = _sessions.get(session_id)
    if not st:
        return
    if failed_model is None or st.model == failed_model:
        st.model = ""
        st.channel_id = None


def get_session_turn_count(session_id: str) -> int:
    st = _sessions.get(session_id)
    return st.turn_count if st else 0


def check_loop_escalation(
    session_id: str,
    messages: list[dict],
    has_tools: bool,
    *,
    current_model: str | None = None,
    wants_json: bool = False,
    has_vision: bool = False,
    est_tokens: int = 0,
) -> tuple[bool, str | None]:
    """
    Detects repeated identical (tool_call + tool_result) cycles in a session.
    Returns (is_loop, escalated_model).
    """
    if not has_tools or not messages or len(messages) < 2:
        return False, None

    last_msg = messages[-1]
    prev_msg = messages[-2]
    if not isinstance(last_msg, dict) or last_msg.get("role") != "tool":
        return False, None

    tc_sig = ""
    if isinstance(prev_msg, dict) and prev_msg.get("role") == "assistant" and prev_msg.get("tool_calls"):
        tc_sig = json.dumps(prev_msg["tool_calls"], sort_keys=True, ensure_ascii=False)[:512]
    res_sig = _extract_text_preview(last_msg.get("content"))
    fp = hashlib.sha256(f"{tc_sig}|{res_sig}".encode("utf-8", errors="ignore")).hexdigest()[:16]

    st = _get_or_create_session(session_id)
    st.recent_fingerprints.append(fp)
    if len(st.recent_fingerprints) > 6:
        st.recent_fingerprints = st.recent_fingerprints[-6:]

    tail = st.recent_fingerprints[-_LOOP_REPEAT_THRESHOLD:]
    if len(tail) == _LOOP_REPEAT_THRESHOLD and len(set(tail)) == 1:
        st.recent_fingerprints.clear()
        exclude = {current_model} if current_model else set()
        candidate = smart_router.pick_escalation_model(
            exclude=exclude,
            est_tokens=est_tokens,
            has_tools=has_tools,
            wants_json=wants_json,
            has_vision=has_vision,
        )
        if candidate:
            log.warning("[LoopBreaker] Session %s repeated tool cycle 3x; escalating to %s", session_id, candidate)
            return True, candidate
    return False, None
