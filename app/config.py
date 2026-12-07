"""
Central configuration for MDD AI Gateway.
Loads variables from local .env if present (without overriding existing env vars).
"""

import os
import sys
from pathlib import Path

_ROOT_DIR = Path(__file__).resolve().parent.parent
_ENV_FILE = _ROOT_DIR / ".env"

if _ENV_FILE.exists():
    for _line in _ENV_FILE.read_text(encoding="utf-8", errors="ignore").splitlines():
        _line = _line.strip()
        if not _line or _line.startswith("#") or "=" not in _line:
            continue
        _k, _v = _line.split("=", 1)
        os.environ.setdefault(_k.strip(), _v.strip().strip('"').strip("'"))

APP_VERSION = "3.0.0"

PORT = int(os.getenv("MDD_PORT", os.getenv("MADAD_PORT", "7171")))
HOST = os.getenv("MDD_HOST", os.getenv("MADAD_HOST", "0.0.0.0"))
LOG_LEVEL = os.getenv("MDD_LOG_LEVEL", "INFO").upper()
ACCESS_LOG = os.getenv("MDD_ACCESS_LOG", "0").lower() in ("1", "true", "yes")

NEW_API_BASE = os.getenv("NEW_API_BASE", "http://localhost:3030/v1")
MASTER_TOKEN = os.getenv("MASTER_TOKEN", "")
DB_PATH = os.getenv("NEW_API_DB_PATH", "/mnt/date/docker_compose/new-api/data/one-api.db")
LOG_DIR = os.getenv("NEW_API_LOG_DIR", "/mnt/date/docker_compose/new-api/data/logs")

GATEWAY_HUB_DIR = os.getenv("GATEWAY_HUB_DIR", "/mnt/date/my_project/ai-gateway-hub")
if GATEWAY_HUB_DIR and GATEWAY_HUB_DIR not in sys.path:
    sys.path.insert(0, GATEWAY_HUB_DIR)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
TEMPLATES_DIR = os.path.join(BASE_DIR, "templates")
STATIC_DIR = os.path.join(BASE_DIR, "static")
