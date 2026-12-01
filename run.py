#!/usr/bin/env python3
"""
تشغيل خادم بوابة مدد AI عبر Uvicorn ASGI
"""

import uvicorn
from app.config import HOST, PORT

if __name__ == "__main__":
    print(f"🚀 Launching MDD AI Gateway (FastAPI + Uvicorn) at http://localhost:{PORT}")
    uvicorn.run("app.main:app", host=HOST, port=PORT, reload=False, log_level="warning")
