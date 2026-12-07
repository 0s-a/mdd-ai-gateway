#!/usr/bin/env python3
"""
تشغيل خادم بوابة مدد AI عبر Uvicorn ASGI
"""

import uvicorn

from app.config import ACCESS_LOG, HOST, LOG_LEVEL, PORT
from app.core.logging_setup import configure_logging

if __name__ == "__main__":
    configure_logging(LOG_LEVEL)
    print(f"🚀 Launching MDD AI Gateway (FastAPI + Uvicorn) at http://localhost:{PORT}")
    uvicorn.run(
        "app.main:app",
        host=HOST,
        port=PORT,
        reload=False,
        log_level=LOG_LEVEL.lower(),
        access_log=ACCESS_LOG,
        log_config=None,
    )
