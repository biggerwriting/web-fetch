"""
web/server.py — FastAPI application entry point.

Run with:
  uvicorn web.server:app --host 127.0.0.1 --port 8765
"""

import sys
from pathlib import Path
from fastapi import FastAPI
from fastapi.responses import FileResponse
from web.api import router

app = FastAPI(title="XHS Search History", docs_url=None, redoc_url=None)
app.include_router(router, prefix="/api")

_STATIC_DIR = Path(__file__).parent / "static"


@app.get("/")
def index() -> FileResponse:
    """Serve the single-page frontend."""
    return FileResponse(str(_STATIC_DIR / "index.html"))
