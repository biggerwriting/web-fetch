"""
web/api.py — JSON API endpoints for the XHS web viewer.

Three routes:
  GET /api/keywords             → list of keyword stats
  GET /api/notes?keyword=X      → notes for a keyword
  GET /api/note/{note_id}       → full note detail
"""

import sys
from pathlib import Path

# Ensure project root is importable (needed when run via uvicorn)
_ROOT = Path(__file__).parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

import storage
from fastapi import APIRouter, HTTPException

router = APIRouter()


@router.get("/keywords")
def get_keywords() -> list[dict]:
    """Return all keywords with note count and last search time."""
    return storage.get_keywords_stats()


@router.get("/notes")
def get_notes(keyword: str) -> list[dict]:
    """Return notes list for a keyword (from most recent search run)."""
    return storage.get_notes_for_web(keyword)


@router.get("/note/{note_id}")
def get_note_detail(note_id: str) -> dict:
    """Return full note data including author and comments."""
    detail = storage.get_note_detail(note_id)
    if not detail:
        raise HTTPException(status_code=404, detail="Note not found")
    return detail
