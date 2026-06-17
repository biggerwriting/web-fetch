"""Tests for new deep-fetch storage functions."""

import json
import os
import sys
import tempfile
from pathlib import Path

# Point storage at a temp DB so tests don't pollute ~/.xhs/
tmp_dir = tempfile.mkdtemp()
os.environ["XHS_DB_PATH"] = str(Path(tmp_dir) / "test.db")

# Patch DB_PATH before importing storage
import importlib
sys.path.insert(0, str(Path(__file__).parent.parent))
import storage
storage.DB_PATH = Path(tmp_dir) / "test.db"


def _sample_note(note_id="abc123", keyword="写作") -> dict:
    return {
        "note_id": note_id,
        "keyword": keyword,
        "title": "测试帖子",
        "content": "这是正文",
        "image_urls": ["https://img.example.com/1.jpg"],
        "cover_url": "https://img.example.com/cover.jpg",
        "likes": 100,
        "collects": 50,
        "comments_count": 10,
        "published_at": "2026-06-17",
        "author_user_id": "user001",
        "author_nickname": "小明",
        "author_avatar": "https://avatar.example.com/1.jpg",
        "url": "https://www.xiaohongshu.com/explore/abc123",
        "deep_fetched_at": "2026-06-17T10:00:00",
    }


def _sample_author() -> dict:
    return {
        "user_id": "user001",
        "nickname": "小明",
        "avatar_url": "https://avatar.example.com/1.jpg",
        "bio": "爱写作",
        "fans": 1234,
        "following": 56,
        "likes_received": 9999,
        "recent_notes": [{"title": "帖子A", "cover_url": "", "likes": 100}],
        "fetched_at": "2026-06-17T10:00:00",
    }


def test_upsert_note_insert():
    storage.upsert_note(_sample_note())
    assert storage.get_note_deep_status("abc123") is True


def test_upsert_note_no_deep_fetch():
    note = _sample_note("xyz999")
    note["deep_fetched_at"] = None
    note["content"] = None
    storage.upsert_note(note)
    assert storage.get_note_deep_status("xyz999") is False


def test_upsert_note_keyword_merge():
    storage.upsert_note(_sample_note("merge01", keyword="写作"))
    storage.upsert_note(_sample_note("merge01", keyword="减肥"))
    detail = storage.get_note_detail("merge01")
    keywords = detail["note"]["keyword"]
    assert "写作" in keywords
    assert "减肥" in keywords


def test_save_author():
    storage.save_author(_sample_author())
    detail = storage.get_note_detail("abc123")
    assert detail["author"]["nickname"] == "小明"
    assert detail["author"]["fans"] == 1234


def test_save_comments():
    storage.save_comments("abc123", [
        {"author_name": "评论者A", "author_avatar": "", "content": "好帖！", "likes": 5, "created_at": "3天前"},
        {"author_name": "评论者B", "author_avatar": "", "content": "学到了", "likes": 2, "created_at": "1天前"},
    ])
    detail = storage.get_note_detail("abc123")
    assert len(detail["comments"]) == 2
    assert detail["comments"][0]["content"] == "好帖！"


def test_save_comments_replaces_existing():
    storage.save_comments("abc123", [
        {"author_name": "新评论者", "author_avatar": "", "content": "新评论", "likes": 1, "created_at": "刚刚"},
    ])
    detail = storage.get_note_detail("abc123")
    assert len(detail["comments"]) == 1
    assert detail["comments"][0]["content"] == "新评论"


def test_get_note_detail_missing():
    result = storage.get_note_detail("nonexistent_id")
    assert result == {}


def test_get_keywords_stats():
    # Seed searches table
    storage.save("测试词", 7, 10, [
        {"id": "s1", "title": "t", "published_at": "2026-06-17",
         "likes": 10, "collects": 5, "comments": 2,
         "author": "A", "author_user_id": "u1", "author_avatar": "",
         "cover_url": "", "image_urls": [], "type": "normal",
         "url": "https://www.xiaohongshu.com/explore/s1"}
    ])
    stats = storage.get_keywords_stats()
    keywords = [s["keyword"] for s in stats]
    assert "测试词" in keywords
    match = next(s for s in stats if s["keyword"] == "测试词")
    assert match["note_count"] >= 1


def test_get_notes_for_web():
    notes = storage.get_notes_for_web("测试词")
    assert len(notes) >= 1
    assert "note_id" in notes[0]
    assert "title" in notes[0]
    assert "deep_fetched_at" in notes[0]
