"""
Structured Runtime Logging, Secret Redaction & X-Request-ID Context Propagation.
"""

from contextvars import ContextVar, Token
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import re
import sys
import uuid

from app.core import sanitizer

_request_id_ctx: ContextVar[str] = ContextVar("mdd_request_id", default="")
_VALID_REQ_ID_RE = re.compile(r"^[A-Za-z0-9._\-]{1,48}$")


def new_request_id() -> str:
    return uuid.uuid4().hex[:12]


def sanitize_request_id(raw: str | None) -> str:
    val = (raw or "").strip()
    if val and _VALID_REQ_ID_RE.match(val):
        return val
    return new_request_id()


def get_request_id() -> str:
    return _request_id_ctx.get()


def set_request_id(req_id: str) -> Token:
    return _request_id_ctx.set(req_id)


def reset_request_id(token: Token) -> None:
    _request_id_ctx.reset(token)


class _RequestContextFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = get_request_id() or "-"
        return True


class _SecretRedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            rendered = record.getMessage()
            redacted = sanitizer._redact_secrets(rendered)
            if redacted != rendered:
                record.msg = redacted
                record.args = ()
        except Exception:
            if isinstance(record.msg, str):
                record.msg = sanitizer._redact_secrets(record.msg)
        return True


class _JsonLineFormatter(logging.Formatter):
    """Formats structured single-line JSON log records safe for downstream ingestion."""

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S"),
            "level": record.levelname,
            "logger": record.name,
            "request_id": getattr(record, "request_id", "-") or "-",
            "message": record.getMessage(),
        }
        return json.dumps(payload, ensure_ascii=False)


_CONFIGURED = False


def configure_logging(level: str | None = None, *, force: bool = False) -> None:
    global _CONFIGURED
    if _CONFIGURED and not force:
        return

    from app.config import LOG_LEVEL

    lvl_name = (level or LOG_LEVEL or "INFO").upper()
    numeric_level = getattr(logging, lvl_name, logging.INFO)

    formatter = logging.Formatter(
        fmt="%(asctime)s %(levelname)-7s [%(name)s] [req=%(request_id)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    root = logging.getLogger()
    root.setLevel(numeric_level)

    handler: logging.StreamHandler | None = None
    json_handler: RotatingFileHandler | None = None
    for existing in root.handlers:
        if getattr(existing, "_mdd_structured", False):
            handler = existing
        elif getattr(existing, "_mdd_jsonl", False):
            json_handler = existing

    if handler is None:
        root.handlers.clear()
        handler = logging.StreamHandler(sys.stdout)
        handler._mdd_structured = True  # type: ignore[attr-defined]
        handler.addFilter(_RequestContextFilter())
        handler.addFilter(_SecretRedactingFilter())
        root.addHandler(handler)

    handler.setLevel(numeric_level)
    handler.setFormatter(formatter)

    raw_json_path = os.getenv("MDD_JSON_LOG_FILE", "").strip()
    if raw_json_path.lower() not in ("0", "false", "off", "no"):
        target_path = Path(raw_json_path) if raw_json_path else (Path(__file__).resolve().parent.parent.parent / "logs" / "gateway.jsonl")
        if json_handler is None:
            try:
                target_path.parent.mkdir(parents=True, exist_ok=True)
                json_handler = RotatingFileHandler(
                    str(target_path),
                    maxBytes=10 * 1024 * 1024,
                    backupCount=5,
                    encoding="utf-8",
                )
                json_handler._mdd_jsonl = True  # type: ignore[attr-defined]
                json_handler.addFilter(_RequestContextFilter())
                json_handler.addFilter(_SecretRedactingFilter())
                json_handler.setFormatter(_JsonLineFormatter())
                root.addHandler(json_handler)
            except OSError:
                json_handler = None
        if json_handler is not None:
            json_handler.setLevel(numeric_level)

    for noisy in ("httpx", "httpcore", "hpack", "urllib3"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    for uv_name in ("uvicorn", "uvicorn.error"):
        uv_log = logging.getLogger(uv_name)
        uv_log.handlers.clear()
        uv_log.propagate = True
        uv_log.setLevel(numeric_level)

    _CONFIGURED = True
