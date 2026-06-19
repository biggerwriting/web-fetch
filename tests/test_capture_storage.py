"""Tests for capture storage functions."""
import json
import sys
import tempfile
from pathlib import Path

tmp_dir = tempfile.mkdtemp()

sys.path.insert(0, str(Path(__file__).parent.parent))
import storage
storage.DB_PATH = Path(tmp_dir) / "test_capture.db"

import pytest


# ─── save_capture ────────────────────────────────────────────────────────────

def test_save_capture_xhs_returns_saved():
    data = {
        "url": "https://www.xiaohongshu.com/explore/note001",
        "platform": "xhs",
        "page_type": "note",
        "title": "测试笔记",
        "summary": "摘要内容",
        "raw_json": {"note_id": "note001"},
        "platform_data": {
            "note_id": "note001",
            "author_name": "作者A",
            "author_id": "uid001",
            "likes": 2900,
            "collects": 890,
            "comments": 42,
            "tags": ["写作", "效率"],
            "images": ["https://img1.example.com/a.jpg"],
            "video_url": None,
        },
    }
    result = storage.save_capture(data)
    assert result["status"] == "saved"
    assert isinstance(result["id"], int)


def test_save_capture_duplicate_returns_duplicate():
    data = {
        "url": "https://www.xiaohongshu.com/explore/note_dup",
        "platform": "xhs",
        "page_type": "note",
        "title": "重复笔记",
        "summary": "",
        "raw_json": {},
        "platform_data": {
            "note_id": "note_dup", "author_name": "A", "author_id": "u1",
            "likes": 0, "collects": 0, "comments": 0,
            "tags": [], "images": [], "video_url": None,
        },
    }
    storage.save_capture(data)
    result = storage.save_capture(data)  # second time
    assert result["status"] == "duplicate"
    assert result["id"] is None


def test_save_capture_web_page():
    data = {
        "url": "https://mp.weixin.qq.com/s/abc123",
        "platform": "web",
        "page_type": "page",
        "title": "公众号文章",
        "summary": "文章摘要",
        "raw_json": {},
        "platform_data": {
            "og_image": "https://img.example.com/cover.jpg",
            "main_text": "正文内容前两千字",
        },
    }
    result = storage.save_capture(data)
    assert result["status"] == "saved"


# ─── get_daily_captures ──────────────────────────────────────────────────────

def _insert_daily_captures_fixtures():
    """Insert two records needed by daily-captures tests (idempotent via duplicate handling)."""
    storage.save_capture({
        "url": "https://example.com/daily-xhs-fixture",
        "platform": "xhs",
        "page_type": "note",
        "title": "每日测试笔记",
        "summary": "",
        "raw_json": {},
        "platform_data": {
            "note_id": "daily_fixture_note", "author_name": "B", "author_id": "u2",
            "likes": 1, "collects": 0, "comments": 0,
            "tags": [], "images": [], "video_url": None,
        },
    })
    storage.save_capture({
        "url": "https://example.com/daily-web-fixture",
        "platform": "web",
        "page_type": "page",
        "title": "每日测试网页",
        "summary": "",
        "raw_json": {},
        "platform_data": {"og_image": "", "main_text": ""},
    })


def test_get_daily_captures_returns_todays_records():
    _insert_daily_captures_fixtures()
    from datetime import date
    today = date.today().isoformat()
    records = storage.get_daily_captures(today)
    assert isinstance(records, list)
    assert len(records) >= 2


def test_get_daily_captures_fields():
    _insert_daily_captures_fixtures()
    from datetime import date
    today = date.today().isoformat()
    records = storage.get_daily_captures(today)
    first = records[0]
    for field in ("id", "url", "platform", "title", "captured_at",
                  "is_starred", "platform_detail"):
        assert field in first, f"missing field: {field}"


# ─── star / delete ───────────────────────────────────────────────────────────

def test_star_capture():
    data = {
        "url": "https://example.com/star-test",
        "platform": "web",
        "page_type": "page",
        "title": "标星测试",
        "summary": "",
        "raw_json": {},
        "platform_data": {"og_image": "", "main_text": ""},
    }
    r = storage.save_capture(data)
    storage.star_capture(r["id"], True)
    from datetime import date
    today = date.today().isoformat()
    records = storage.get_daily_captures(today)
    match = next((x for x in records if x["id"] == r["id"]), None)
    assert match is not None
    assert match["is_starred"] == 1


def test_delete_capture_soft():
    data = {
        "url": "https://example.com/delete-test",
        "platform": "web",
        "page_type": "page",
        "title": "删除测试",
        "summary": "",
        "raw_json": {},
        "platform_data": {"og_image": "", "main_text": ""},
    }
    r = storage.save_capture(data)
    storage.delete_capture(r["id"])
    from datetime import date
    today = date.today().isoformat()
    records = storage.get_daily_captures(today)
    ids = [x["id"] for x in records]
    assert r["id"] not in ids  # soft-deleted 不出现在列表中


# ─── batch ───────────────────────────────────────────────────────────────────

def test_batch_save_captures():
    items = [
        {
            "url": f"https://example.com/batch-{i}",
            "platform": "web", "page_type": "page",
            "title": f"批量{i}", "summary": "", "raw_json": {},
            "platform_data": {"og_image": "", "main_text": ""},
        }
        for i in range(3)
    ]
    result = storage.batch_save_captures(items)
    assert result["saved"] == 3
    assert result["duplicates"] == 0


# ─── history dates ───────────────────────────────────────────────────────────

def test_get_capture_history_dates():
    dates = storage.get_capture_history_dates()
    assert isinstance(dates, list)
    assert len(dates) >= 1
    from datetime import date
    assert date.today().isoformat() in dates


# ─── cleanup ─────────────────────────────────────────────────────────────────

def test_cleanup_deletes_old_unstarred():
    """Unstarred records older than 30 days are hard-deleted by cleanup."""
    from datetime import datetime, timedelta, date

    data = {
        "url": "https://example.com/old-unstarred",
        "platform": "web",
        "page_type": "page",
        "title": "旧未标星",
        "summary": "",
        "raw_json": {},
        "platform_data": {"og_image": "", "main_text": ""},
    }
    r = storage.save_capture(data)
    assert r["status"] == "saved"
    capture_id = r["id"]

    # Backdate captured_at to 40 days ago so it falls outside the 30-day window
    old_date = (datetime.now() - timedelta(days=40)).isoformat()
    with storage._connect() as conn:
        conn.execute(
            "UPDATE captures SET captured_at=? WHERE id=?",
            (old_date, capture_id),
        )

    storage.cleanup_old_captures()

    # Record must be hard-deleted (no longer in DB)
    with storage._connect() as conn:
        row = conn.execute(
            "SELECT id FROM captures WHERE id=?", (capture_id,)
        ).fetchone()
    assert row is None, "old unstarred capture should be hard-deleted"


def test_cleanup_does_not_delete_starred():
    """Starred records survive cleanup even if old."""
    import sqlite3
    from datetime import datetime, timedelta
    old_date = (datetime.now() - timedelta(days=40)).isoformat()

    data = {
        "url": "https://example.com/old-starred",
        "platform": "web", "page_type": "page",
        "title": "旧但标星", "summary": "", "raw_json": {},
        "platform_data": {"og_image": "", "main_text": ""},
    }
    r = storage.save_capture(data)
    storage.star_capture(r["id"], True)

    # Backdate captured_at to simulate old record
    with storage._connect() as conn:
        conn.execute(
            "UPDATE captures SET captured_at=? WHERE id=?",
            (old_date, r["id"])
        )

    storage.cleanup_old_captures()

    with storage._connect() as conn:
        row = conn.execute(
            "SELECT is_deleted FROM captures WHERE id=?", (r["id"],)
        ).fetchone()
    assert row is not None
    assert row["is_deleted"] == 0
