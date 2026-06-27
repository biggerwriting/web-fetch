"""
web/capture_api.py — Capture API endpoints for the browser extension.

Routes:
  POST   /api/captures              → save one capture
  POST   /api/captures/batch        → bulk save (offline queue flush)
  GET    /api/review/daily          → daily review list
  GET    /api/review/history        → dates with captures
  PATCH  /api/captures/{id}         → star/unstar
  DELETE /api/captures/{id}         → soft-delete
  POST   /api/captures/bulk-delete  → soft-delete many
"""

import sys
from pathlib import Path

_ROOT = Path(__file__).parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

import storage
import web.image_cache as ic
from datetime import date as _date
from fastapi import APIRouter
from pydantic import BaseModel
from typing import Any, Optional

router = APIRouter()


# ── request models ────────────────────────────────────────────────────────────

class CaptureIn(BaseModel):
    url: str
    platform: str
    page_type: Optional[str] = "page"
    title: Optional[str] = ""
    summary: Optional[str] = ""
    raw_json: Optional[Any] = None
    platform_data: Optional[dict] = None


class BatchIn(BaseModel):
    items: list[CaptureIn]


class StarIn(BaseModel):
    is_starred: bool


class BulkDeleteIn(BaseModel):
    ids: list[int]


class ImgCacheIn(BaseModel):
    url: str
    note_id: str
    data: str   # base64 data URL: "data:image/jpeg;base64,..."


# ── routes ────────────────────────────────────────────────────────────────────

@router.post("/captures")
def post_capture(body: CaptureIn) -> dict:
    """Receive one captured page from the extension."""
    result = storage.save_capture(body.model_dump())
    return result


@router.post("/captures/batch")
def post_captures_batch(body: BatchIn) -> dict:
    """Bulk-receive captures from the offline queue."""
    items = [item.model_dump() for item in body.items]
    return storage.batch_save_captures(items)


@router.get("/review/daily")
def get_review_daily(date: Optional[str] = None) -> list[dict]:
    """Return captures for a date (default: today). Also triggers cleanup.
    XHS image URLs are transparently substituted with local /local-images/ paths
    when the image has been cached.
    """
    storage.cleanup_old_captures()
    date_str = date or _date.today().isoformat()
    captures = storage.get_daily_captures(date_str)

    # Collect all CDN image URLs from XHS captures
    all_cdn_urls: list[str] = [
        url
        for c in captures
        if c.get("platform") == "xhs"
        for url in (c.get("platform_detail") or {}).get("images") or []
    ]

    if all_cdn_urls:
        # Batch lookup — {cdn_url: local_filename}
        local_map = storage.lookup_image_cache(all_cdn_urls)
        for c in captures:
            if c.get("platform") != "xhs":
                continue
            pd = c.get("platform_detail") or {}
            imgs = pd.get("images") or []
            if imgs and local_map:
                pd["images"] = [
                    f"/local-images/{local_map[u]}" if u in local_map else u
                    for u in imgs
                ]

    return captures


@router.get("/review/history")
def get_review_history() -> list[str]:
    """Return dates that have at least one capture."""
    return storage.get_capture_history_dates()


@router.patch("/captures/{capture_id}")
def patch_capture(capture_id: int, body: StarIn) -> dict:
    """Star or unstar a capture."""
    storage.star_capture(capture_id, body.is_starred)
    return {"ok": True}


@router.delete("/captures/{capture_id}")
def delete_capture(capture_id: int) -> dict:
    """Soft-delete a capture."""
    storage.delete_capture(capture_id)
    return {"ok": True}


@router.post("/captures/bulk-delete")
def bulk_delete(body: BulkDeleteIn) -> dict:
    """Soft-delete multiple captures."""
    storage.bulk_delete_captures(body.ids)
    return {"ok": True}


@router.post("/img-cache")
def post_img_cache(body: ImgCacheIn) -> dict:
    """Receive a base64-encoded image blob from the extension and cache locally."""
    try:
        mime_type, raw_bytes = ic.parse_data_url(body.data)
    except Exception:
        return {"filename": "", "status": "error"}

    filename = ic.url_to_filename(body.url, mime_type)
    is_new = ic.save_image_file(filename, raw_bytes)
    storage.save_image_cache(body.url, filename)

    return {"filename": filename, "status": "saved" if is_new else "exists"}
