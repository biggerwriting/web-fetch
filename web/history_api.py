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
import urllib.request
import web.image_cache as _ic
from fastapi import APIRouter, BackgroundTasks, HTTPException
from pydantic import BaseModel
from typing import Any, Optional

router = APIRouter()

_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)


def _download_image(url: str) -> None:
    """Download one CDN image server-side and cache locally. Silent on failure."""
    if not url or not url.startswith("http"):
        return
    try:
        # Skip if already cached on disk
        mime_guess = "image/webp" if "webp" in url.lower() else "image/jpeg"
        filename = _ic.url_to_filename(url, mime_guess)
        if (_ic.IMAGES_DIR / filename).exists():
            storage.save_image_cache(url, filename)
            return

        req = urllib.request.Request(
            url,
            headers={
                "Referer": "https://www.xiaohongshu.com/",
                "User-Agent": _UA,
                "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
            },
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            ct = resp.headers.get("Content-Type", "").split(";")[0].strip()
            mime = ct if ct.startswith("image/") else mime_guess
            filename = _ic.url_to_filename(url, mime)
            data = resp.read()

        if _ic.save_image_file(filename, data):
            storage.save_image_cache(url, filename)
    except Exception:
        pass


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
    red_id: Optional[str] = ""
    ip_location: Optional[str] = ""
    total_likes: Optional[int] = 0
    gender: Optional[int] = 0
    posts: Optional[list[Any]] = []


class ProfilePostsIn(BaseModel):
    user_id: str
    posts: list[Any]


# ── POST routes ───────────────────────────────────────────────────────────────

@router.post("/history/note-detail")
def post_note_detail(body: NoteDetailIn, background_tasks: BackgroundTasks) -> dict:
    """Save one note detail from the extension; kick off server-side image download."""
    note = body.model_dump()
    storage.upsert_note_detail(note)
    for img_url in note.get("images") or []:
        background_tasks.add_task(_download_image, img_url)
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

def _substitute_local_images(imgs: list[str], only_local: bool = True) -> list[str]:
    """Replace CDN URLs with /local-images/... paths.
    If only_local=True, exclude images that aren't locally cached yet.
    """
    if not imgs:
        return []
    local_map = storage.lookup_image_cache(imgs)
    if only_local:
        return [f"/local-images/{local_map[u]}" for u in imgs if u in local_map]
    return [f"/local-images/{local_map[u]}" if u in local_map else u for u in imgs]


@router.get("/history/notes")
def get_history_notes(
    q: Optional[str] = "",
    date: Optional[str] = "",
    limit: int = 50,
    offset: int = 0,
) -> list[dict]:
    """List/search note details. Images replaced with local-only paths."""
    notes = storage.search_note_details(q or "", date or "", limit, offset)
    all_urls = [u for n in notes for u in (n.get("images") or [])]
    if all_urls:
        local_map = storage.lookup_image_cache(all_urls)
        for n in notes:
            n["images"] = [
                f"/local-images/{local_map[u]}"
                for u in (n.get("images") or [])
                if u in local_map
            ]
    return notes


@router.get("/history/note/{note_id}")
def get_history_note(note_id: str) -> dict:
    """Return one note detail + comments. Images replaced with local-only paths."""
    result = storage.get_note_detail_full(note_id)
    if not result:
        raise HTTPException(status_code=404, detail="Note not found")
    note = result["note"]
    note["images"] = _substitute_local_images(note.get("images") or [])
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
