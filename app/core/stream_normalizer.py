"""
Stream Normalizer & Non-Stream Tool/JSON Repair.
Ensures OpenAI SSE tool_calls compatibility and repairs truncated JSON arguments.
"""

import json


def normalize_sse_chunk(chunk: bytes) -> bytes:
    """Fast-path SSE normalizer ensuring tool_calls deltas include type='function'."""
    if b'"tool_calls"' not in chunk or b'"function"' not in chunk:
        return chunk
    try:
        lines = chunk.split(b"\n")
        changed = False
        out_lines = []
        for line in lines:
            s = line.strip()
            if s.startswith(b"data: ") and s != b"data: [DONE]" and b'"tool_calls"' in s:
                obj = json.loads(s[6:])
                for ch in obj.get("choices") or ():
                    delta = ch.get("delta") if isinstance(ch, dict) else None
                    if isinstance(delta, dict) and isinstance(delta.get("tool_calls"), list):
                        for tc in delta["tool_calls"]:
                            if isinstance(tc, dict) and "function" in tc and not tc.get("type"):
                                tc["type"] = "function"
                                changed = True
                if changed:
                    out_lines.append(b"data: " + json.dumps(obj, ensure_ascii=False).encode("utf-8"))
                    continue
            out_lines.append(line)
        return b"\n".join(out_lines) if changed else chunk
    except Exception:
        return chunk


def _try_repair_json_str(raw: str) -> str:
    s = raw.strip()
    if not s:
        return "{}"
    try:
        json.loads(s)
        return raw
    except Exception:
        pass
    # Attempt simple bracket balancing for truncated JSON objects
    open_braces = s.count("{") - s.count("}")
    open_brackets = s.count("[") - s.count("]")
    if open_braces >= 0 and open_brackets >= 0 and (open_braces + open_brackets) <= 4:
        candidate = s + ("]" * open_brackets) + ("}" * open_braces)
        try:
            json.loads(candidate)
            return candidate
        except Exception:
            pass
    return raw


def repair_non_stream_body(body: bytes) -> bytes:
    """Repairs truncated tool_calls arguments JSON in non-streaming responses."""
    try:
        obj = json.loads(body)
        changed = False
        for ch in obj.get("choices") or ():
            msg = ch.get("message") if isinstance(ch, dict) else None
            if not isinstance(msg, dict):
                continue
            for tc in msg.get("tool_calls") or ():
                if isinstance(tc, dict) and isinstance(tc.get("function"), dict):
                    if not tc.get("type"):
                        tc["type"] = "function"
                        changed = True
                    args = tc["function"].get("arguments")
                    if isinstance(args, str):
                        repaired = _try_repair_json_str(args)
                        if repaired != args:
                            tc["function"]["arguments"] = repaired
                            changed = True
        return json.dumps(obj, ensure_ascii=False).encode("utf-8") if changed else body
    except Exception:
        return body
