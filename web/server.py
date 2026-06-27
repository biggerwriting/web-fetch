"""
web/server.py — FastAPI application entry point.

Run with:
  uvicorn web.server:app --host 127.0.0.1 --port 8765
"""

import sys
from pathlib import Path
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from web.api import router as xhs_router
from web.capture_api import router as capture_router
from web.history_api import router as history_router
import web.image_cache as _ic

app = FastAPI(title="XHS Search History", docs_url=None, redoc_url=None)

# Allow Chrome extension (chrome-extension://*) to call the local API
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],   # local-only server; extension origin varies by install
    allow_methods=["GET", "POST", "PATCH", "DELETE"],
    allow_headers=["Content-Type"],
)

app.include_router(xhs_router, prefix="/api")
app.include_router(capture_router, prefix="/api")
app.include_router(history_router, prefix="/api")

# Serve locally cached images
_ic.IMAGES_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/local-images", StaticFiles(directory=str(_ic.IMAGES_DIR)), name="local-images")

_STATIC_DIR = Path(__file__).parent / "static"


@app.get("/")
def index() -> FileResponse:
    """Serve the XHS search history SPA."""
    return FileResponse(str(_STATIC_DIR / "index.html"))


@app.get("/review")
def review() -> FileResponse:
    """Serve the daily review page."""
    return FileResponse(str(_STATIC_DIR / "review.html"))


@app.get("/history")
def history() -> FileResponse:
    """Serve the history browser SPA."""
    return FileResponse(str(_STATIC_DIR / "history.html"))


@app.get("/users")
def users() -> FileResponse:
    """Serve the user profiles page."""
    return FileResponse(str(_STATIC_DIR / "users.html"))
