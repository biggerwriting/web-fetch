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
from datetime import date as _date
from fastapi import APIRouter, HTTPException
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
    """Return captures for a date (default: today). Also triggers cleanup."""
    storage.cleanup_old_captures()
    date_str = date or _date.today().isoformat()
    return storage.get_daily_captures(date_str)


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
