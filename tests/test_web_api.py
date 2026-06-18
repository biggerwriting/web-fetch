"""Tests for FastAPI web API endpoints."""

import json
import sys
import tempfile
import os
from pathlib import Path

tmp_dir = tempfile.mkdtemp()

# Patch storage DB path before importing anything
sys.path.insert(0, str(Path(__file__).parent.parent))
import storage
storage.DB_PATH = Path(tmp_dir) / "test_api.db"

# Now import web modules (they import storage)
from fastapi.testclient import TestClient
from web.server import app

client = TestClient(app)


def _seed_data():
    """Seed minimal test data."""
    storage.save("测试", 7, 5, [
        {
            "id": "note001",
            "title": "测试帖子标题",
            "published_at": "2026-06-17",
            "likes": 500, "collects": 200, "comments": 30,
            "author": "测试作者", "author_user_id": "user001",
            "author_avatar": "", "cover_url": "",
            "image_urls": [], "type": "normal",
            "url": "https://www.xiaohongshu.com/explore/note001",
        }
    ])
    storage.upsert_note({
        "note_id": "note001", "keyword": "测试",
        "title": "测试帖子标题", "content": "这是正文内容。",
        "image_urls": [], "cover_url": "",
        "likes": 500, "collects": 200, "comments_count": 30,
        "published_at": "2026-06-17",
        "author_user_id": "user001", "author_nickname": "测试作者",
        "author_avatar": "", "url": "https://www.xiaohongshu.com/explore/note001",
        "deep_fetched_at": "2026-06-17T10:00:00",
    })
    storage.save_author({
        "user_id": "user001", "nickname": "测试作者",
        "avatar_url": "", "bio": "测试简介",
        "fans": 999, "following": 50, "likes_received": 5000,
        "recent_notes": [], "fetched_at": "2026-06-17T10:00:00",
    })
    storage.save_comments("note001", [
        {"author_name": "路人甲", "author_avatar": "",
         "content": "好帖！", "likes": 3, "created_at": "1天前"},
    ])


_seed_data()


def test_get_keywords():
    resp = client.get("/api/keywords")
    assert resp.status_code == 200
    data = resp.json()
    assert isinstance(data, list)
    assert any(k["keyword"] == "测试" for k in data)


def test_get_keywords_fields():
    resp = client.get("/api/keywords")
    item = next(k for k in resp.json() if k["keyword"] == "测试")
    assert "note_count" in item
    assert "last_searched_at" in item


def test_get_notes():
    resp = client.get("/api/notes", params={"keyword": "测试"})
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) >= 1
    note = data[0]
    assert note["note_id"] == "note001"
    assert note["title"] == "测试帖子标题"
    assert note["deep_fetched_at"] == "2026-06-17T10:00:00"


def test_get_notes_missing_keyword():
    resp = client.get("/api/notes", params={"keyword": "不存在的词"})
    assert resp.status_code == 200
    assert resp.json() == []


def test_get_note_detail():
    resp = client.get("/api/note/note001")
    assert resp.status_code == 200
    data = resp.json()
    assert data["note"]["content"] == "这是正文内容。"
    assert data["author"]["fans"] == 999
    assert len(data["comments"]) == 1
    assert data["comments"][0]["content"] == "好帖！"


def test_get_note_detail_not_found():
    resp = client.get("/api/note/nonexistent")
    assert resp.status_code == 404


def test_index_html():
    resp = client.get("/")
    assert resp.status_code == 200
    assert "text/html" in resp.headers["content-type"]


def test_get_authors():
    resp = client.get("/api/authors")
    assert resp.status_code == 200
    data = resp.json()
    assert isinstance(data, list)
    # The seeded author (user001, fans=999) should be present
    assert any(a["user_id"] == "user001" for a in data)
    author = next(a for a in data if a["user_id"] == "user001")
    assert "nickname" in author
    assert "fans" in author
    assert "note_count" in author


def test_get_author_detail():
    resp = client.get("/api/author/user001")
    assert resp.status_code == 200
    data = resp.json()
    assert data["author"]["nickname"] == "测试作者"
    assert data["author"]["fans"] == 999
    assert isinstance(data["notes"], list)
    # The seeded note001 should appear under this author
    assert any(n["note_id"] == "note001" for n in data["notes"])


def test_get_author_not_found():
    resp = client.get("/api/author/nonexistent_user")
    assert resp.status_code == 404
