"""
Context Optimizer: Cache-First Tiered Tool Pruning & Checkpoint Clearing.
Preserves System + Tool definitions verbatim for Prompt Prefix Caching,
protects active read_file contents, and trims verbose/stale tool outputs.
"""

import json
import re
from copy import deepcopy

_SOFT_TRIM_THRESHOLD_CHARS = 3000
_SOFT_TRIM_HEAD = 900
_SOFT_TRIM_TAIL = 900
_CHECKPOINT_TOKEN_THRESHOLD = 28000
_FORCE_CLEAR_TOKEN_THRESHOLD = 120000
_KEEP_RECENT_MESSAGES = 4
_CHECKPOINT_KEEP_RECENT = 10

_PATH_RE = re.compile(r"([A-Za-z0-9_.\-/]+\.(?:py|js|ts|tsx|jsx|json|md|yaml|yml|sql|sh|html|css))")


def _extract_referenced_paths(messages: list[dict]) -> set[str]:
    paths: set[str] = set()
    for msg in messages[-8:]:
        if not isinstance(msg, dict):
            continue
        raw = json.dumps(msg, ensure_ascii=False) if msg.get("tool_calls") else str(msg.get("content") or "")
        for m in _PATH_RE.findall(raw):
            paths.add(m.rsplit("/", 1)[-1])
    return paths


def _latest_read_indices_by_file(messages: list[dict], active_files: set[str]) -> set[int]:
    """Finds the most recent tool output index for each actively referenced file (via tool_call_id or content)."""
    call_id_to_files: dict[str, set[str]] = {}
    for msg in messages:
        if not isinstance(msg, dict) or msg.get("role") != "assistant":
            continue
        tcs = msg.get("tool_calls")
        if not isinstance(tcs, list):
            continue
        for tc in tcs:
            if not isinstance(tc, dict):
                continue
            tc_id = tc.get("id")
            fn = tc.get("function") or {}
            args = fn.get("arguments")
            if not tc_id or not args:
                continue
            args_str = args if isinstance(args, str) else json.dumps(args, ensure_ascii=False)
            matched = {m.rsplit("/", 1)[-1] for m in _PATH_RE.findall(args_str)}
            if matched:
                call_id_to_files[str(tc_id)] = matched & active_files if active_files else matched

    latest: dict[str, int] = {}
    for idx, msg in enumerate(messages):
        if not isinstance(msg, dict) or msg.get("role") != "tool":
            continue
        tc_id = str(msg.get("tool_call_id") or "")
        if tc_id and tc_id in call_id_to_files:
            for fname in call_id_to_files[tc_id]:
                latest[fname] = idx
        content = msg.get("content")
        if not isinstance(content, str):
            continue
        snippet = content[:2000]
        for fname in active_files:
            if fname in snippet:
                latest[fname] = idx
    return set(latest.values())


def optimize_context(
    messages: list[dict],
    est_tokens: int,
    turn_count: int = 0,
    target_token_budget: int | None = None,
) -> tuple[list[dict], dict]:
    """
    Applies safe tiered pruning to stale tool outputs while preserving
    system prompts, tool definitions, recent turns, and active file reads.
    """
    if not isinstance(messages, list) or len(messages) <= _KEEP_RECENT_MESSAGES + 2:
        return messages, {"chars_saved": 0, "pruned_count": 0}

    if target_token_budget and target_token_budget > 0:
        checkpoint_thresh = max(4000, min(_CHECKPOINT_TOKEN_THRESHOLD, int(target_token_budget * 0.70)))
        force_clear_thresh = max(checkpoint_thresh + 500, min(_FORCE_CLEAR_TOKEN_THRESHOLD, int(target_token_budget * 0.90)))
    else:
        checkpoint_thresh = _CHECKPOINT_TOKEN_THRESHOLD
        force_clear_thresh = _FORCE_CLEAR_TOKEN_THRESHOLD

    is_checkpoint = (
        est_tokens >= force_clear_thresh
        or (est_tokens >= checkpoint_thresh and turn_count > 0 and turn_count % 8 == 0)
    )

    active_files = _extract_referenced_paths(messages)
    protected_tool_indices = _latest_read_indices_by_file(messages, active_files)

    out = deepcopy(messages)
    cutoff_soft = len(out) - _KEEP_RECENT_MESSAGES
    cutoff_hard = len(out) - _CHECKPOINT_KEEP_RECENT
    chars_saved = 0
    pruned_count = 0

    for idx, msg in enumerate(out):
        if not isinstance(msg, dict) or msg.get("role") != "tool":
            continue
        if idx >= cutoff_soft or idx in protected_tool_indices:
            continue

        content = msg.get("content")
        if not isinstance(content, str):
            continue
        orig_len = len(content)

        if is_checkpoint and idx < cutoff_hard and orig_len > 1000:
            msg["content"] = f"[MDD Checkpoint: older tool output cleared ({orig_len} chars)]"
            chars_saved += orig_len - len(msg["content"])
            pruned_count += 1
        elif orig_len > _SOFT_TRIM_THRESHOLD_CHARS:
            omitted = orig_len - (_SOFT_TRIM_HEAD + _SOFT_TRIM_TAIL)
            msg["content"] = (
                content[:_SOFT_TRIM_HEAD]
                + f"\n... [MDD Soft-Trimmed: {omitted} chars omitted] ...\n"
                + content[-_SOFT_TRIM_TAIL:]
            )
            chars_saved += orig_len - len(msg["content"])
            pruned_count += 1

    return out, {"chars_saved": chars_saved, "pruned_count": pruned_count}
