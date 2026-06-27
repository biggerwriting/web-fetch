"""
web/history_api.py — History browser API endpoints.

Routes:
  POST /api/history/note-detail    → save note detail (from extension)
  POST /api/history/comments       → save note comments (from extension)
  POST /api/history/profile        → save author profile (from extension)
  POST /api/history/profile-posts  → update profile posts only (from extension)
  GET  /api/history/notes          → search/list note details
  GET  /api/history/note/{id}      → note detail + comments
  GET  /api/history/profiles       → list captured profiles
  GET  /api/history/profile/{id}   → one profile
"""

import sys
from pathlib import Path

_ROOT = Path(__file__).parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

import storage
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from typing import Any, Optional

router = APIRouter()


# ── request models ────────────────────────────────────────────────────────────

class NoteDetailIn(BaseModel):
    note_id: str
    title: Optional[str] = ""
    full_content: Optional[str] = ""
    images: Optional[list[str]] = []
    video_url: Optional[str] = None
    author_id: Optional[str] = ""
    author_name: Optional[str] = ""
    likes: Optional[int] = 0
    collects: Optional[int] = 0
    comments_count: Optional[int] = 0
    tags: Optional[list[str]] = []
    source_url: Optional[str] = ""


class CommentItem(BaseModel):
    author_name: Optional[str] = ""
    author_avatar: Optional[str] = ""
    content: Optional[str] = ""
    likes: Optional[int] = 0
    created_at: Optional[str] = ""


class CommentsIn(BaseModel):
    note_id: str
    comments: list[CommentItem]


class ProfileIn(BaseModel):
    user_id: str
    nickname: Optional[str] = ""
    avatar_url: Optional[str] = ""
    bio: Optional[str] = ""
    fans: Optional[int] = 0
    following: Optional[int] = 0
    posts: Optional[list[Any]] = []


class ProfilePostsIn(BaseModel):
    user_id: str
    posts: list[Any]


# ── POST routes ───────────────────────────────────────────────────────────────

@router.post("/history/note-detail")
def post_note_detail(body: NoteDetailIn) -> dict:
    """Save one note detail from the extension."""
    storage.upsert_note_detail(body.model_dump())
    return {"status": "ok"}


@router.post("/history/comments")
def post_comments(body: CommentsIn) -> dict:
    """Save comments for a note from the extension."""
    comments = [c.model_dump() for c in body.comments]
    storage.save_note_comments(body.note_id, comments)
    return {"status": "ok", "count": len(comments)}


@router.post("/history/profile")
def post_profile(body: ProfileIn) -> dict:
    """Save an author profile from the extension."""
    storage.upsert_profile(body.model_dump())
    return {"status": "ok"}


@router.post("/history/profile-posts")
def post_profile_posts(body: ProfilePostsIn) -> dict:
    """Update only the posts list for an existing profile (from user/posted API)."""
    storage.update_profile_posts(body.user_id, body.posts)
    return {"status": "ok"}


# ── GET routes ────────────────────────────────────────────────────────────────

@router.get("/history/notes")
def get_history_notes(
    q: Optional[str] = "",
    date: Optional[str] = "",
    limit: int = 50,
    offset: int = 0,
) -> list[dict]:
    """List/search note details."""
    return storage.search_note_details(q or "", date or "", limit, offset)


@router.get("/history/note/{note_id}")
def get_history_note(note_id: str) -> dict:
    """Return one note detail + comments."""
    result = storage.get_note_detail_full(note_id)
    if not result:
        raise HTTPException(status_code=404, detail="Note not found")
    return result


@router.get("/history/profiles")
def get_history_profiles() -> list[dict]:
    """List all captured author profiles."""
    return storage.list_profiles()


@router.get("/history/profile/{user_id}")
def get_history_profile(user_id: str) -> dict:
    """Return one author profile."""
    result = storage.get_profile(user_id)
    if not result:
        raise HTTPException(status_code=404, detail="Profile not found")
    return result
