"""
web/api.py — JSON API endpoints for the XHS web viewer.

Routes:
  GET /api/keywords             → keyword stats list
  GET /api/notes?keyword=X      → notes for a keyword
  GET /api/note/{note_id}       → full note detail (with author + comments)
  GET /api/authors              → all captured authors
  GET /api/author/{user_id}     → author profile + their notes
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


@router.get("/authors")
def get_authors() -> list[dict]:
    """Return all captured authors sorted by fans desc."""
    return storage.get_all_authors()


@router.get("/author/{user_id}")
def get_author(user_id: str) -> dict:
    """Return author profile with all their captured notes."""
    result = storage.get_author_notes(user_id)
    if not result:
        raise HTTPException(status_code=404, detail="Author not found")
    return result
