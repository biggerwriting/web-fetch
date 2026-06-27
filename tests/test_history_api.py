"""Tests for history browser storage and API."""
import sys
import tempfile
from pathlib import Path

tmp_dir = tempfile.mkdtemp()

sys.path.insert(0, str(Path(__file__).parent.parent))
import storage
storage.DB_PATH = Path(tmp_dir) / "test_history.db"

# ── Task 1: storage ───────────────────────────────────────────────────────────

NOTE = {
    "note_id": "note001",
    "title": "测试帖子",
    "full_content": "这是完整正文内容",
    "images": ["https://cdn.xhscdn.com/a.jpg"],
    "video_url": None,
    "author_id": "user001",
    "author_name": "测试作者",
    "likes": 1000,
    "collects": 500,
    "comments_count": 30,
    "tags": ["标签1", "标签2"],
    "source_url": "https://www.xiaohongshu.com/explore/note001",
}

COMMENTS = [
    {"author_name": "评论者A", "author_avatar": "", "content": "好棒！", "likes": 10, "created_at": "2026-06-27T10:00:00"},
    {"author_name": "评论者B", "author_avatar": "", "content": "很有用", "likes": 5, "created_at": "2026-06-27T11:00:00"},
]

PROFILE = {
    "user_id": "user001",
    "nickname": "测试作者",
    "avatar_url": "https://cdn.xhscdn.com/avatar.jpg",
    "bio": "爱写作的人",
    "fans": 5000,
    "following": 200,
    "posts": [{"note_id": "note001", "title": "测试帖子", "cover_url": "", "likes": 1000, "collects": 500}],
}


def test_upsert_note_detail_and_search():
    storage.upsert_note_detail(NOTE)
    results = storage.search_note_details(q="", date="", limit=10, offset=0)
    assert len(results) >= 1
    assert any(r["note_id"] == "note001" for r in results)


def test_search_by_keyword():
    storage.upsert_note_detail(NOTE)
    results = storage.search_note_details(q="完整正文", date="", limit=10, offset=0)
    assert any(r["note_id"] == "note001" for r in results)

    no_results = storage.search_note_details(q="完全不存在的词xxx", date="", limit=10, offset=0)
    assert all(r["note_id"] != "note001" for r in no_results)


def test_save_note_comments_and_get_detail():
    storage.upsert_note_detail(NOTE)
    storage.save_note_comments("note001", COMMENTS)
    detail = storage.get_note_detail_full("note001")
    assert detail["note"]["note_id"] == "note001"
    assert len(detail["comments"]) == 2
    assert detail["comments"][0]["content"] == "好棒！"


def test_save_note_comments_replaces_old():
    storage.save_note_comments("note001", COMMENTS)
    new_comments = [{"author_name": "新评论者", "author_avatar": "", "content": "新评论", "likes": 1, "created_at": ""}]
    storage.save_note_comments("note001", new_comments)
    detail = storage.get_note_detail_full("note001")
    assert len(detail["comments"]) == 1
    assert detail["comments"][0]["content"] == "新评论"


def test_upsert_profile_and_list():
    storage.upsert_profile(PROFILE)
    profiles = storage.list_profiles()
    assert any(p["user_id"] == "user001" for p in profiles)


def test_get_profile():
    storage.upsert_profile(PROFILE)
    p = storage.get_profile("user001")
    assert p["nickname"] == "测试作者"
    assert p["fans"] == 5000
    assert isinstance(p["posts"], list)
    assert len(p["posts"]) == 1


def test_get_note_detail_full_not_found():
    detail = storage.get_note_detail_full("nonexistent_id")
    assert detail == {}


def test_update_profile_posts():
    storage.upsert_profile(PROFILE)
    new_posts = [{"note_id": "note002", "title": "新帖子", "cover_url": "", "likes": 50, "collects": 20}]
    storage.update_profile_posts("user001", new_posts)
    p = storage.get_profile("user001")
    assert len(p["posts"]) == 1
    assert p["posts"][0]["note_id"] == "note002"
    # profile fields preserved
    assert p["nickname"] == "测试作者"
    assert p["fans"] == 5000
