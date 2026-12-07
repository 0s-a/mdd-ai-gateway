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


def _parse_inline_error_obj(obj: object, raw_payload: bytes) -> tuple[int, bytes] | None:
    if isinstance(obj, dict) and isinstance(obj.get("error"), dict) and not obj.get("choices"):
        err = obj["error"]
        raw_code = err.get("code")
        try:
            code = int(raw_code) if raw_code is not None else 502
        except Exception:
            code = 502
        if code < 400 or code > 599:
            code = 502
        return code, raw_payload
    return None


def extract_inline_error(body: bytes) -> tuple[int, bytes] | None:
    """Detects HTTP-200 JSON or SSE `data:` error payloads emitted when `choices` is absent."""
    if not body or b'"error"' not in body:
        return None
    try:
        obj = json.loads(body)
        parsed = _parse_inline_error_obj(obj, body)
        if parsed is not None:
            return parsed
    except Exception:
        pass
    for line in body.splitlines():
        s = line.strip()
        if not s.startswith(b"data:") or s == b"data: [DONE]":
            continue
        raw_json = s[5:].strip()
        if not raw_json or b'"error"' not in raw_json:
            continue
        try:
            obj = json.loads(raw_json)
            parsed = _parse_inline_error_obj(obj, raw_json)
            if parsed is not None:
                return parsed
        except Exception:
            continue
    return None


class SSEStreamProcessor:
    """
    Line-buffered SSE processor that preserves low latency while safely handling
    JSON lines split across TCP chunk boundaries.
    Performs single-pass:
      - tool_calls normalization (ensuring type='function')
      - token usage extraction (prompt_tokens, completion_tokens)
      - inline SSE error detection (e.g. OpenRouter HTTP-200 error chunks)
      - optional Gemini thought_signature callback
    """

    def __init__(self, is_gemini: bool = False, on_thought_obj=None) -> None:
        self.is_gemini = is_gemini
        self._on_thought_obj = on_thought_obj
        self._buf = b""
        self.prompt_tokens = 0
        self.completion_tokens = 0
        self.output_chars = 0
        self.inline_error: tuple[int, str] | None = None

    def _process_line(self, line: bytes) -> bytes:
        # Preserve original line ending (\r\n or \n or none)
        if line.endswith(b"\r\n"):
            body, ending = line[:-2], b"\r\n"
        elif line.endswith(b"\n"):
            body, ending = line[:-1], b"\n"
        else:
            body, ending = line, b""

        s = body.strip()
        if not s.startswith(b"data:") or s == b"data: [DONE]":
            return line

        needs_choices = b'"choices"' in s
        needs_usage = b'"usage"' in s
        needs_error = b'"error"' in s
        needs_tools = b'"tool_calls"' in s and b'"function"' in s
        needs_thought = self.is_gemini and self._on_thought_obj is not None and b"thought_signature" in s
        if not (needs_choices or needs_usage or needs_error or needs_tools or needs_thought):
            return line

        raw_json = s[5:].strip()
        if not raw_json or raw_json == b"[DONE]":
            return line

        try:
            obj = json.loads(raw_json)
        except Exception:
            return line

        if not isinstance(obj, dict):
            return line

        if needs_choices:
            for ch in obj.get("choices") or ():
                delta = ch.get("delta") if isinstance(ch, dict) else None
                if isinstance(delta, dict):
                    for tk in ("content", "reasoning_content", "reasoning"):
                        tv = delta.get(tk)
                        if isinstance(tv, str):
                            self.output_chars += len(tv)
                    if isinstance(delta.get("tool_calls"), list):
                        for tc in delta["tool_calls"]:
                            if isinstance(tc, dict):
                                fn = tc.get("function")
                                if isinstance(fn, dict):
                                    if isinstance(fn.get("name"), str):
                                        self.output_chars += len(fn["name"])
                                    if isinstance(fn.get("arguments"), str):
                                        self.output_chars += len(fn["arguments"])

        if needs_error and isinstance(obj.get("error"), dict):
            err = obj["error"]
            try:
                ecode = int(err.get("code") or 502)
            except Exception:
                ecode = 502
            if ecode < 400 or ecode > 599:
                ecode = 502
            self.inline_error = (ecode, json.dumps(obj, ensure_ascii=False))

        if needs_usage:
            usage = obj.get("usage")
            if isinstance(usage, dict):
                p = int(usage.get("prompt_tokens", 0) or 0)
                c = int(usage.get("completion_tokens", 0) or 0)
                if p > 0:
                    self.prompt_tokens = p
                if c > 0:
                    self.completion_tokens = c

        if needs_thought:
            try:
                self._on_thought_obj(obj)
            except Exception:
                pass

        if needs_tools:
            changed = False
            for ch in obj.get("choices") or ():
                delta = ch.get("delta") if isinstance(ch, dict) else None
                if isinstance(delta, dict) and isinstance(delta.get("tool_calls"), list):
                    for tc in delta["tool_calls"]:
                        if isinstance(tc, dict) and "function" in tc and not tc.get("type"):
                            tc["type"] = "function"
                            changed = True
            if changed:
                return b"data: " + json.dumps(obj, ensure_ascii=False).encode("utf-8") + ending

        return line

    def feed(self, chunk: bytes) -> bytes:
        if not chunk:
            return b""
        data = self._buf + chunk
        last_nl = data.rfind(b"\n")
        if last_nl == -1:
            self._buf = data
            return b""
        complete = data[: last_nl + 1]
        self._buf = data[last_nl + 1 :]
        out = [self._process_line(ln) for ln in complete.splitlines(keepends=True)]
        return b"".join(out)

    def flush(self) -> bytes:
        if not self._buf:
            return b""
        rem = self._buf
        self._buf = b""
        return self._process_line(rem)
