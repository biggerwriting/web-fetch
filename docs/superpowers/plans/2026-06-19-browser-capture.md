# 浏览器被动采集系统 实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 构建 Chrome 扩展 + 本地 FastAPI 后端，用户正常浏览时自动保存小红书笔记（API拦截）和其他所有网页（DOM解析），配合每日回顾页面管理内容。

**Architecture:** Chrome 扩展通过在小红书页面注入 fetch/XHR 拦截器获取 API 响应原始 JSON；对其他网页用 Content Script 提取 DOM 信息；数据通过 HTTP POST 发送到本地 FastAPI 服务（`localhost:8765`），存入 SQLite；每日回顾页面允许标星/删除。

**Tech Stack:** Manifest V3 Chrome Extension (Vanilla JS), Python FastAPI + SQLite (现有), pytest + TestClient

## Global Constraints

- 本地服务端口：`8765`（现有 `uvicorn web.server:app --port 8765`）
- 数据库文件：`~/.xhs/history.db`（现有，共用）
- 所有新 Python 文件放项目根或 `web/` 目录，跟现有结构一致
- Chrome 扩展目录：`extension/`（项目根下新建）
- 测试文件：`tests/test_capture_storage.py` 和 `tests/test_capture_api.py`
- 不修改现有 `searches`、`notes`、`authors` 表和相关函数

---

## 文件变更一览

```
新建：
  extension/manifest.json
  extension/background/service-worker.js
  extension/content/xhs-main.js        ← MAIN world，拦截 fetch/XHR
  extension/content/xhs-bridge.js      ← ISOLATED world，转发到 SW
  extension/content/generic.js         ← 所有其他页面 DOM 解析
  extension/popup/popup.html
  extension/popup/popup.js
  web/capture_api.py
  web/static/review.html
  tests/test_capture_storage.py
  tests/test_capture_api.py

修改：
  storage.py     ← 新增 3 张表 + 8 个函数（追加到文件末尾）
  web/server.py  ← 引入 capture_api router + CORS + review.html 路由
```

---

## Task 1: 存储层 — 3 张新表 + CRUD 函数

**Files:**
- Modify: `storage.py`（在文件末尾追加）
- Create: `tests/test_capture_storage.py`

**Interfaces:**
- Produces:
  - `save_capture(data: dict) -> dict` → `{"id": int, "status": "saved"|"duplicate"}`
  - `batch_save_captures(items: list[dict]) -> dict` → `{"saved": int, "duplicates": int}`
  - `get_daily_captures(date_str: str) -> list[dict]`
  - `get_capture_history_dates() -> list[str]`
  - `star_capture(capture_id: int, starred: bool) -> None`
  - `delete_capture(capture_id: int) -> None`
  - `bulk_delete_captures(ids: list[int]) -> None`
  - `cleanup_old_captures() -> None`

---

- [ ] **Step 1.1: 写失败测试**

新建 `tests/test_capture_storage.py`：

```python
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

def test_get_daily_captures_returns_todays_records():
    from datetime import date
    today = date.today().isoformat()
    records = storage.get_daily_captures(today)
    # We saved 2 non-duplicate records above (note001, web page)
    assert isinstance(records, list)
    assert len(records) >= 2


def test_get_daily_captures_fields():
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
```

- [ ] **Step 1.2: 运行测试确认全部失败**

```bash
cd /Users/tongqianwen/ExpProjects/learn/web-fetch
.venv/bin/pytest tests/test_capture_storage.py -v 2>&1 | head -40
```

预期：所有测试 `FAILED`，错误是 `AttributeError: module 'storage' has no attribute 'save_capture'`

- [ ] **Step 1.3: 实现 — 在 `storage.py` 末尾追加新代码**

在 `storage.py` 文件的**最末尾**追加以下内容（不修改现有代码）：

```python


# ═══════════════════════════════════════════════════════════════════════════════
# Browser Capture — 被动浏览采集
# ═══════════════════════════════════════════════════════════════════════════════

def _init_capture_tables() -> None:
    """Create capture tables if they don't exist."""
    with _connect() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS captures (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                url         TEXT    NOT NULL,
                platform    TEXT    NOT NULL,
                page_type   TEXT,
                title       TEXT,
                summary     TEXT,
                captured_at TEXT    NOT NULL,
                is_starred  INTEGER DEFAULT 0,
                is_deleted  INTEGER DEFAULT 0,
                raw_json    TEXT,
                UNIQUE(url, platform)
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS xhs_notes_capture (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                capture_id  INTEGER REFERENCES captures(id) ON DELETE CASCADE,
                note_id     TEXT,
                author_name TEXT,
                author_id   TEXT,
                likes       INTEGER DEFAULT 0,
                collects    INTEGER DEFAULT 0,
                comments    INTEGER DEFAULT 0,
                tags        TEXT,
                images      TEXT,
                video_url   TEXT
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS web_pages_capture (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                capture_id  INTEGER REFERENCES captures(id) ON DELETE CASCADE,
                og_image    TEXT,
                main_text   TEXT
            )
        """)


def save_capture(data: dict) -> dict:
    """
    Save one captured page.  Returns {"id": N, "status": "saved"|"duplicate"}.

    data keys:
        url, platform, page_type, title, summary, raw_json,
        platform_data (dict — fields depend on platform)
    """
    _init_capture_tables()
    from datetime import datetime
    captured_at = datetime.now().isoformat(timespec="seconds")

    try:
        with _connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO captures
                    (url, platform, page_type, title, summary, captured_at, raw_json)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    data["url"],
                    data["platform"],
                    data.get("page_type", "page"),
                    data.get("title", ""),
                    data.get("summary", ""),
                    captured_at,
                    json.dumps(data.get("raw_json") or {}, ensure_ascii=False),
                ),
            )
            capture_id = cur.lastrowid
    except sqlite3.IntegrityError:
        # UNIQUE(url, platform) violation → duplicate
        return {"id": None, "status": "duplicate"}

    pd = data.get("platform_data") or {}
    with _connect() as conn:
        if data["platform"] == "xhs":
            conn.execute(
                """
                INSERT INTO xhs_notes_capture
                    (capture_id, note_id, author_name, author_id,
                     likes, collects, comments, tags, images, video_url)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    capture_id,
                    pd.get("note_id", ""),
                    pd.get("author_name", ""),
                    pd.get("author_id", ""),
                    pd.get("likes", 0),
                    pd.get("collects", 0),
                    pd.get("comments", 0),
                    json.dumps(pd.get("tags") or [], ensure_ascii=False),
                    json.dumps(pd.get("images") or [], ensure_ascii=False),
                    pd.get("video_url"),
                ),
            )
        else:
            conn.execute(
                """
                INSERT INTO web_pages_capture (capture_id, og_image, main_text)
                VALUES (?, ?, ?)
                """,
                (
                    capture_id,
                    pd.get("og_image", ""),
                    (pd.get("main_text") or "")[:2000],
                ),
            )

    return {"id": capture_id, "status": "saved"}


def batch_save_captures(items: list[dict]) -> dict:
    """Bulk save up to 50 captures. Returns {"saved": N, "duplicates": M}."""
    saved = 0
    duplicates = 0
    for item in items[:50]:
        result = save_capture(item)
        if result["status"] == "saved":
            saved += 1
        else:
            duplicates += 1
    return {"saved": saved, "duplicates": duplicates}


def get_daily_captures(date_str: str) -> list[dict]:
    """
    Return all non-deleted captures for a given date (YYYY-MM-DD),
    newest first.  Each record includes platform_detail from the
    corresponding child table.
    """
    _init_capture_tables()
    with _connect() as conn:
        rows = conn.execute(
            """
            SELECT id, url, platform, page_type, title, summary,
                   captured_at, is_starred
            FROM captures
            WHERE captured_at LIKE ?
              AND is_deleted = 0
            ORDER BY captured_at DESC
            """,
            (f"{date_str}%",),
        ).fetchall()

    result = []
    for row in rows:
        record = dict(row)
        capture_id = record["id"]
        platform = record["platform"]

        # Attach platform-specific detail
        with _connect() as conn:
            if platform == "xhs":
                detail = conn.execute(
                    "SELECT * FROM xhs_notes_capture WHERE capture_id=?",
                    (capture_id,),
                ).fetchone()
                if detail:
                    d = dict(detail)
                    d["tags"] = json.loads(d.get("tags") or "[]")
                    d["images"] = json.loads(d.get("images") or "[]")
                    record["platform_detail"] = d
                else:
                    record["platform_detail"] = {}
            else:
                detail = conn.execute(
                    "SELECT * FROM web_pages_capture WHERE capture_id=?",
                    (capture_id,),
                ).fetchone()
                record["platform_detail"] = dict(detail) if detail else {}

        result.append(record)
    return result


def get_capture_history_dates() -> list[str]:
    """Return distinct dates (YYYY-MM-DD) that have at least one capture, newest first."""
    _init_capture_tables()
    with _connect() as conn:
        rows = conn.execute(
            """
            SELECT DISTINCT substr(captured_at, 1, 10) AS d
            FROM captures
            WHERE is_deleted = 0
            ORDER BY d DESC
            """
        ).fetchall()
    return [row["d"] for row in rows]


def star_capture(capture_id: int, starred: bool) -> None:
    """Set or unset the star on a capture."""
    _init_capture_tables()
    with _connect() as conn:
        conn.execute(
            "UPDATE captures SET is_starred=? WHERE id=?",
            (1 if starred else 0, capture_id),
        )


def delete_capture(capture_id: int) -> None:
    """Soft-delete a capture (sets is_deleted=1)."""
    _init_capture_tables()
    with _connect() as conn:
        conn.execute(
            "UPDATE captures SET is_deleted=1 WHERE id=?",
            (capture_id,),
        )


def bulk_delete_captures(ids: list[int]) -> None:
    """Soft-delete multiple captures."""
    if not ids:
        return
    _init_capture_tables()
    placeholders = ",".join("?" * len(ids))
    with _connect() as conn:
        conn.execute(
            f"UPDATE captures SET is_deleted=1 WHERE id IN ({placeholders})",
            ids,
        )


def cleanup_old_captures() -> None:
    """
    Hard-delete captures that are:
    - NOT starred
    - is_deleted=1 for more than 7 days, OR
    - is_deleted=0 but older than 30 days
    """
    _init_capture_tables()
    from datetime import datetime, timedelta
    cutoff_normal = (datetime.now() - timedelta(days=30)).isoformat()
    cutoff_deleted = (datetime.now() - timedelta(days=7)).isoformat()
    with _connect() as conn:
        conn.execute(
            """
            DELETE FROM captures
            WHERE is_starred = 0
              AND (
                (is_deleted = 0 AND captured_at < ?)
                OR
                (is_deleted = 1 AND captured_at < ?)
              )
            """,
            (cutoff_normal, cutoff_deleted),
        )
```

- [ ] **Step 1.4: 运行测试确认全部通过**

```bash
.venv/bin/pytest tests/test_capture_storage.py -v
```

预期：所有测试 `PASSED`

- [ ] **Step 1.5: Commit**

```bash
git add storage.py tests/test_capture_storage.py
git commit -m "feat: add capture storage layer (3 tables + 8 CRUD functions)"
```

---

## Task 2: FastAPI Capture API

**Files:**
- Create: `web/capture_api.py`
- Modify: `web/server.py`
- Create: `tests/test_capture_api.py`

**Interfaces:**
- Consumes: `storage.save_capture`, `storage.batch_save_captures`, `storage.get_daily_captures`, `storage.get_capture_history_dates`, `storage.star_capture`, `storage.delete_capture`, `storage.bulk_delete_captures`, `storage.cleanup_old_captures`
- Produces (HTTP endpoints):
  - `POST /api/captures` → `{"id": int, "status": str}`
  - `POST /api/captures/batch` → `{"saved": int, "duplicates": int}`
  - `GET /api/review/daily?date=YYYY-MM-DD` → `list[dict]`
  - `GET /api/review/history` → `list[str]`
  - `PATCH /api/captures/{id}` body `{"is_starred": bool}` → `{"ok": true}`
  - `DELETE /api/captures/{id}` → `{"ok": true}`
  - `POST /api/captures/bulk-delete` body `{"ids": [int]}` → `{"ok": true}`

---

- [ ] **Step 2.1: 写失败测试**

新建 `tests/test_capture_api.py`：

```python
"""Tests for capture API endpoints."""
import sys
import tempfile
from pathlib import Path

tmp_dir = tempfile.mkdtemp()

sys.path.insert(0, str(Path(__file__).parent.parent))
import storage
storage.DB_PATH = Path(tmp_dir) / "test_capture_api.db"

from fastapi.testclient import TestClient
from web.server import app

client = TestClient(app)

XHS_PAYLOAD = {
    "url": "https://www.xiaohongshu.com/explore/apitest001",
    "platform": "xhs",
    "page_type": "note",
    "title": "API测试笔记",
    "summary": "测试摘要",
    "raw_json": {"note_id": "apitest001"},
    "platform_data": {
        "note_id": "apitest001",
        "author_name": "测试作者",
        "author_id": "uid_api",
        "likes": 1000,
        "collects": 500,
        "comments": 30,
        "tags": ["测试"],
        "images": ["https://img.example.com/1.jpg"],
        "video_url": None,
    },
}

WEB_PAYLOAD = {
    "url": "https://mp.weixin.qq.com/s/webapitest",
    "platform": "web",
    "page_type": "page",
    "title": "公众号测试",
    "summary": "摘要",
    "raw_json": {},
    "platform_data": {"og_image": "", "main_text": "正文"},
}


def test_post_capture_saved():
    resp = client.post("/api/captures", json=XHS_PAYLOAD)
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "saved"
    assert isinstance(data["id"], int)


def test_post_capture_duplicate():
    client.post("/api/captures", json=XHS_PAYLOAD)  # already saved above
    resp = client.post("/api/captures", json=XHS_PAYLOAD)
    assert resp.status_code == 200
    assert resp.json()["status"] == "duplicate"


def test_post_capture_web_page():
    resp = client.post("/api/captures", json=WEB_PAYLOAD)
    assert resp.status_code == 200
    assert resp.json()["status"] == "saved"


def test_get_review_daily():
    from datetime import date
    resp = client.get("/api/review/daily", params={"date": date.today().isoformat()})
    assert resp.status_code == 200
    data = resp.json()
    assert isinstance(data, list)
    assert len(data) >= 1


def test_get_review_history():
    resp = client.get("/api/review/history")
    assert resp.status_code == 200
    data = resp.json()
    assert isinstance(data, list)
    from datetime import date
    assert date.today().isoformat() in data


def test_patch_capture_star():
    resp = client.post("/api/captures", json={
        **WEB_PAYLOAD, "url": "https://example.com/star-api-test",
    })
    capture_id = resp.json()["id"]
    patch_resp = client.patch(f"/api/captures/{capture_id}", json={"is_starred": True})
    assert patch_resp.status_code == 200
    assert patch_resp.json() == {"ok": True}


def test_delete_capture():
    resp = client.post("/api/captures", json={
        **WEB_PAYLOAD, "url": "https://example.com/delete-api-test",
    })
    capture_id = resp.json()["id"]
    del_resp = client.delete(f"/api/captures/{capture_id}")
    assert del_resp.status_code == 200
    assert del_resp.json() == {"ok": True}


def test_batch_save():
    items = [
        {**WEB_PAYLOAD, "url": f"https://example.com/batch-api-{i}"}
        for i in range(3)
    ]
    resp = client.post("/api/captures/batch", json={"items": items})
    assert resp.status_code == 200
    data = resp.json()
    assert data["saved"] == 3
    assert data["duplicates"] == 0


def test_bulk_delete():
    ids = []
    for i in range(2):
        r = client.post("/api/captures", json={
            **WEB_PAYLOAD, "url": f"https://example.com/bulk-del-{i}",
        })
        ids.append(r.json()["id"])
    resp = client.post("/api/captures/bulk-delete", json={"ids": ids})
    assert resp.status_code == 200
    assert resp.json() == {"ok": True}
```

- [ ] **Step 2.2: 运行测试确认失败**

```bash
.venv/bin/pytest tests/test_capture_api.py -v 2>&1 | head -30
```

预期：`FAILED` — `404 Not Found` 或 import error

- [ ] **Step 2.3: 创建 `web/capture_api.py`**

```python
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
```

- [ ] **Step 2.4: 修改 `web/server.py` — 引入 CORS + capture router + review 路由**

将 `web/server.py` 完整替换为：

```python
"""
web/server.py — FastAPI application entry point.

Run with:
  uvicorn web.server:app --host 127.0.0.1 --port 8765
"""

import sys
from pathlib import Path
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from web.api import router as xhs_router
from web.capture_api import router as capture_router

app = FastAPI(title="XHS Search History", docs_url=None, redoc_url=None)

# Allow Chrome extension (chrome-extension://*) to call the local API
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],   # local-only server; extension origin varies by install
    allow_methods=["GET", "POST", "PATCH", "DELETE"],
    allow_headers=["Content-Type"],
)

app.include_router(xhs_router, prefix="/api")
app.include_router(capture_router, prefix="/api")

_STATIC_DIR = Path(__file__).parent / "static"


@app.get("/")
def index() -> FileResponse:
    """Serve the XHS search history SPA."""
    return FileResponse(str(_STATIC_DIR / "index.html"))


@app.get("/review")
def review() -> FileResponse:
    """Serve the daily review page."""
    return FileResponse(str(_STATIC_DIR / "review.html"))
```

- [ ] **Step 2.5: 运行测试确认全部通过**

```bash
.venv/bin/pytest tests/test_capture_api.py -v
```

预期：所有测试 `PASSED`

- [ ] **Step 2.6: Commit**

```bash
git add web/capture_api.py web/server.py tests/test_capture_api.py
git commit -m "feat: add capture API endpoints + CORS + review route"
```

---

## Task 3: Chrome 扩展核心 — Manifest + Service Worker

**Files:**
- Create: `extension/manifest.json`
- Create: `extension/background/service-worker.js`

**Interfaces:**
- Service Worker 接收来自 Content Script 的消息格式：
  ```js
  // XHS
  { type: "CAPTURE", platform: "xhs", notes: [{...}], source_url: "https://..." }
  // 通用网页
  { type: "CAPTURE", platform: "web", url, title, summary, og_image, main_text }
  ```
- Service Worker 向 FastAPI 发送：`POST http://localhost:8765/api/captures`

---

- [ ] **Step 3.1: 创建 `extension/` 目录结构**

```bash
mkdir -p extension/background extension/content extension/popup extension/icons
```

- [ ] **Step 3.2: 创建 `extension/manifest.json`**

```json
{
  "manifest_version": 3,
  "name": "Web Capture",
  "version": "1.0.0",
  "description": "被动采集浏览内容到本地知识库",

  "permissions": [
    "storage",
    "tabs",
    "activeTab"
  ],

  "host_permissions": [
    "*://*.xiaohongshu.com/*",
    "*://*.*/*"
  ],

  "background": {
    "service_worker": "background/service-worker.js"
  },

  "content_scripts": [
    {
      "matches": ["*://*.xiaohongshu.com/*"],
      "js": ["content/xhs-main.js"],
      "world": "MAIN",
      "run_at": "document_start"
    },
    {
      "matches": ["*://*.xiaohongshu.com/*"],
      "js": ["content/xhs-bridge.js"],
      "world": "ISOLATED",
      "run_at": "document_start"
    },
    {
      "matches": [
        "*://*/*",
        "file:///*"
      ],
      "exclude_matches": [
        "*://*.xiaohongshu.com/*"
      ],
      "js": ["content/generic.js"],
      "world": "ISOLATED",
      "run_at": "document_idle"
    }
  ],

  "action": {
    "default_popup": "popup/popup.html",
    "default_title": "Web Capture"
  }
}
```

- [ ] **Step 3.3: 创建 `extension/background/service-worker.js`**

```js
/**
 * service-worker.js
 *
 * Responsibilities:
 *  1. Receive CAPTURE messages from content scripts
 *  2. POST each capture to http://localhost:8765/api/captures
 *  3. If server is unreachable, queue in chrome.storage.local
 *  4. On startup, flush offline queue
 */

const API_BASE = 'http://localhost:8765/api';
const QUEUE_KEY = 'capture_queue';
const MAX_QUEUE = 500;

// ── startup: flush any offline queue ─────────────────────────────────────────

self.addEventListener('activate', () => {
  flushQueue();
});

// ── message handler ───────────────────────────────────────────────────────────

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (msg.type !== 'CAPTURE') return false;

  // XHS: msg.notes is an array of note objects
  if (msg.platform === 'xhs' && Array.isArray(msg.notes)) {
    Promise.all(msg.notes.map(note => sendCapture(noteToPayload(note))))
      .then(() => sendResponse({ ok: true }));
    return true; // keep channel open for async response
  }

  // Generic web page
  if (msg.platform === 'web') {
    sendCapture(webToPayload(msg))
      .then(() => sendResponse({ ok: true }));
    return true;
  }

  return false;
});

// ── send one capture to FastAPI ───────────────────────────────────────────────

async function sendCapture(payload) {
  try {
    const resp = await fetch(`${API_BASE}/captures`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    await flushQueue(); // opportunistically flush queue on success
    return await resp.json();
  } catch (_err) {
    await enqueue(payload);
    return null;
  }
}

// ── offline queue helpers ─────────────────────────────────────────────────────

async function enqueue(payload) {
  const { [QUEUE_KEY]: queue = [] } = await chrome.storage.local.get(QUEUE_KEY);
  const trimmed = queue.slice(-(MAX_QUEUE - 1)); // keep newest MAX_QUEUE-1
  trimmed.push(payload);
  await chrome.storage.local.set({ [QUEUE_KEY]: trimmed });
}

async function flushQueue() {
  const { [QUEUE_KEY]: queue = [] } = await chrome.storage.local.get(QUEUE_KEY);
  if (queue.length === 0) return;

  try {
    const resp = await fetch(`${API_BASE}/captures/batch`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ items: queue }),
    });
    if (resp.ok) {
      await chrome.storage.local.set({ [QUEUE_KEY]: [] });
    }
  } catch (_err) {
    // Server still down — leave queue as-is
  }
}

// ── payload builders ──────────────────────────────────────────────────────────

function noteToPayload(note) {
  return {
    url: note.url || `https://www.xiaohongshu.com/explore/${note.note_id}`,
    platform: 'xhs',
    page_type: 'note',
    title: note.title || '',
    summary: note.desc || '',
    raw_json: note,
    platform_data: {
      note_id: note.note_id || '',
      author_name: note.author_name || '',
      author_id: note.author_id || '',
      likes: note.likes || 0,
      collects: note.collects || 0,
      comments: note.comments || 0,
      tags: note.tags || [],
      images: note.images || [],
      video_url: note.video_url || null,
    },
  };
}

function webToPayload(msg) {
  return {
    url: msg.url,
    platform: 'web',
    page_type: 'page',
    title: msg.title || '',
    summary: msg.summary || '',
    raw_json: {},
    platform_data: {
      og_image: msg.og_image || '',
      main_text: (msg.main_text || '').slice(0, 2000),
    },
  };
}
```

- [ ] **Step 3.4: 验证扩展可加载（手动）**

1. 打开 Chrome → `chrome://extensions/`
2. 开启「开发者模式」
3. 点「加载已解压的扩展程序」→ 选择 `extension/` 目录
4. 确认扩展出现且**无报错**（不需要 content scripts 尚未创建，只要不崩溃）

- [ ] **Step 3.5: Commit**

```bash
git add extension/
git commit -m "feat: chrome extension core — manifest + service worker"
```

---

## Task 4: XHS Fetch 拦截器

**Files:**
- Create: `extension/content/xhs-main.js`（MAIN world）
- Create: `extension/content/xhs-bridge.js`（ISOLATED world）

**Data Flow:**
```
XHS 页面发出 fetch/XHR → xhs-main.js 拦截 → window.postMessage →
xhs-bridge.js 接收 → chrome.runtime.sendMessage → service-worker.js
```

---

- [ ] **Step 4.1: 创建 `extension/content/xhs-main.js`**

运行在页面上下文（MAIN world），可以直接访问 `window.fetch`：

```js
/**
 * xhs-main.js — runs in MAIN world, intercepts XHS API responses.
 *
 * Watched endpoints:
 *   edith.xiaohongshu.com/api/sns/web/v1/search/notes   (search results)
 *   edith.xiaohongshu.com/api/sns/web/v4/note/feed       (note feed / detail)
 *   edith.xiaohongshu.com/api/sns/web/v1/homefeed        (homepage feed)
 */

const XHS_API_PATTERNS = [
  '/api/sns/web/v1/search/notes',
  '/api/sns/web/v4/note/feed',
  '/api/sns/web/v1/homefeed',
];

function isXhsApiUrl(url) {
  if (!url || !url.includes('edith.xiaohongshu.com')) return false;
  return XHS_API_PATTERNS.some(p => url.includes(p));
}

// ── count normalizer (mirrors Python _parse_count) ───────────────────────────

function parseCount(raw) {
  if (raw == null || raw === false) return 0;
  const s = String(raw).trim();
  if (!s || ['0', '—', '-', 'false', 'null'].includes(s)) return 0;
  if (s.includes('亿')) return Math.round(parseFloat(s) * 1e8);
  if (s.includes('万')) return Math.round(parseFloat(s) * 1e4);
  return parseInt(s, 10) || 0;
}

// ── extract notes from one API response body ──────────────────────────────────

function extractNotes(data) {
  const items =
    data?.data?.items ||
    data?.items ||
    [];

  const notes = [];
  const seen = new Set();

  for (const item of items) {
    const card = item.note_card || item;
    const note_id = String(item.id || card.note_id || '');
    if (!note_id || seen.has(note_id)) continue;
    seen.add(note_id);

    // Cover
    const cover = card.cover || {};
    const cover_url = cover.url_default || cover.url_pre || '';

    // Images — prefer WB_DFT scene
    const images = [];
    for (const img of card.image_list || []) {
      const info = (img.info_list || []).find(i => i.image_scene === 'WB_DFT');
      if (info?.url) images.push(info.url);
      else if (img.url) images.push(img.url);
    }
    if (images.length === 0 && cover_url) images.push(cover_url);

    // Video URL (h264 preferred)
    let video_url = null;
    const streams = card.video?.media?.stream || {};
    const h264 = streams.h264?.[0];
    if (h264) video_url = h264.master_url || h264.backup_urls?.[0] || null;

    // Counts
    const interact = card.interact_info || {};
    const likes    = parseCount(interact.liked_count    || interact.like_count);
    const collects = parseCount(interact.collected_count || interact.collect_count);
    const comments = parseCount(interact.comment_count  || interact.comments_count);

    // Author
    const user = card.user || {};

    // Tags
    const tags = (card.tag_list || []).map(t => t.name).filter(Boolean);

    notes.push({
      note_id,
      title:       card.display_title || card.title || '',
      desc:        card.desc || '',
      author_name: user.nickname || user.nick_name || '',
      author_id:   user.user_id || '',
      likes,
      collects,
      comments,
      tags,
      images,
      video_url,
      url: `https://www.xiaohongshu.com/explore/${note_id}`,
    });
  }
  return notes;
}

// ── intercept window.fetch ────────────────────────────────────────────────────

const _origFetch = window.fetch;
window.fetch = async function (...args) {
  const response = await _origFetch.apply(this, args);
  const url = typeof args[0] === 'string' ? args[0] : args[0]?.url || '';

  if (isXhsApiUrl(url)) {
    response.clone().json().then(data => {
      const notes = extractNotes(data);
      if (notes.length > 0) {
        window.postMessage(
          { __xhsCapture: true, notes, source_url: url },
          '*'
        );
      }
    }).catch(() => {});
  }

  return response;
};

// ── intercept XMLHttpRequest ──────────────────────────────────────────────────

const _origOpen = XMLHttpRequest.prototype.open;
const _origSend = XMLHttpRequest.prototype.send;

XMLHttpRequest.prototype.open = function (method, url, ...rest) {
  this.__xhs_url = url;
  return _origOpen.apply(this, [method, url, ...rest]);
};

XMLHttpRequest.prototype.send = function (...args) {
  if (this.__xhs_url && isXhsApiUrl(this.__xhs_url)) {
    this.addEventListener('load', () => {
      try {
        const data = JSON.parse(this.responseText);
        const notes = extractNotes(data);
        if (notes.length > 0) {
          window.postMessage(
            { __xhsCapture: true, notes, source_url: this.__xhs_url },
            '*'
          );
        }
      } catch (_e) {}
    });
  }
  return _origSend.apply(this, args);
};
```

- [ ] **Step 4.2: 创建 `extension/content/xhs-bridge.js`**

运行在 ISOLATED world，接收 postMessage 并转发给 Service Worker：

```js
/**
 * xhs-bridge.js — ISOLATED world bridge.
 * Listens for postMessage from xhs-main.js and forwards to service worker.
 */

window.addEventListener('message', (event) => {
  // Only accept messages from the same page
  if (event.source !== window) return;
  if (!event.data?.__xhsCapture) return;

  chrome.runtime.sendMessage({
    type: 'CAPTURE',
    platform: 'xhs',
    notes: event.data.notes,
    source_url: event.data.source_url,
  });
});
```

- [ ] **Step 4.3: 手动测试 XHS 拦截**

1. 在 `chrome://extensions/` 点「刷新」重新加载扩展
2. 确保本地服务在运行：
   ```bash
   .venv/bin/uvicorn web.server:app --host 127.0.0.1 --port 8765
   ```
3. 打开 `https://www.xiaohongshu.com`，搜索任意关键词（如「写作」）
4. 打开 Chrome DevTools → Application → Storage → Extension Storage → 确认 `capture_queue` 为空（说明数据已成功发出）
5. 访问 `http://localhost:8765/api/review/daily` → 确认返回的列表中有 `platform: "xhs"` 的记录

- [ ] **Step 4.4: Commit**

```bash
git add extension/content/xhs-main.js extension/content/xhs-bridge.js
git commit -m "feat: xhs fetch/xhr interceptor (MAIN world + ISOLATED bridge)"
```

---

## Task 5: 通用网页 Content Script + Popup

**Files:**
- Create: `extension/content/generic.js`
- Create: `extension/popup/popup.html`
- Create: `extension/popup/popup.js`

---

- [ ] **Step 5.1: 创建 `extension/content/generic.js`**

```js
/**
 * generic.js — DOM capture for all non-XHS pages.
 * Runs at document_idle (after page fully loaded).
 *
 * Skips: chrome://, about:, extension pages, localhost.
 */

(function () {
  const url = location.href;

  // Skip non-HTTP pages and local server itself
  if (!/^https?:\/\//.test(url)) return;
  if (/localhost|127\.0\.0\.1/.test(url)) return;
  if (url.includes('xiaohongshu.com')) return; // handled by xhs scripts

  const title = document.title || '';

  const getMeta = (selectors) => {
    for (const sel of selectors) {
      const el = document.querySelector(sel);
      const val = el?.getAttribute('content') || el?.textContent;
      if (val?.trim()) return val.trim();
    }
    return '';
  };

  const summary = getMeta([
    'meta[name="description"]',
    'meta[property="og:description"]',
    'meta[name="twitter:description"]',
  ]);

  const og_image = getMeta([
    'meta[property="og:image"]',
    'meta[name="twitter:image"]',
  ]);

  // Extract main text from common article containers, fallback to body
  const mainSelectors = [
    'article', 'main', '[role="main"]',
    '.article-content', '.post-content', '.entry-content',
    '#content', '#main-content',
  ];
  let mainText = '';
  for (const sel of mainSelectors) {
    const el = document.querySelector(sel);
    if (el) {
      mainText = el.innerText || '';
      break;
    }
  }
  if (!mainText) mainText = document.body?.innerText || '';
  mainText = mainText.replace(/\s+/g, ' ').trim().slice(0, 2000);

  chrome.runtime.sendMessage({
    type: 'CAPTURE',
    platform: 'web',
    url,
    title,
    summary,
    og_image,
    main_text: mainText,
  });
})();
```

- [ ] **Step 5.2: 创建 `extension/popup/popup.html`**

```html
<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <style>
    * { box-sizing: border-box; margin: 0; padding: 0; }
    body {
      width: 220px;
      font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
      background: #0f0f0f;
      color: #e8e8e8;
      padding: 16px;
    }
    h1 { font-size: 13px; font-weight: 600; margin-bottom: 12px; color: #ff2d55; }
    .row { display: flex; justify-content: space-between; font-size: 12px;
           margin-bottom: 8px; color: #aaa; }
    .row span:last-child { color: #e8e8e8; font-weight: 500; }
    .status { font-size: 11px; margin-top: 12px; padding: 6px 10px;
              border-radius: 6px; text-align: center; }
    .status.ok  { background: #1a2a1a; color: #4caf50; }
    .status.err { background: #2a1a1a; color: #f44336; }
    a { display: block; margin-top: 12px; text-align: center;
        font-size: 11px; color: #ff2d55; text-decoration: none; }
    a:hover { text-decoration: underline; }
  </style>
</head>
<body>
  <h1>📚 Web Capture</h1>
  <div class="row"><span>今日采集</span><span id="today-count">—</span></div>
  <div class="row"><span>待同步</span><span id="queue-count">—</span></div>
  <div id="status" class="status">检查中...</div>
  <a id="review-link" href="http://localhost:8765/review" target="_blank">
    打开每日回顾 →
  </a>
  <script src="popup.js"></script>
</body>
</html>
```

- [ ] **Step 5.3: 创建 `extension/popup/popup.js`**

```js
const API = 'http://localhost:8765/api';

async function init() {
  const statusEl = document.getElementById('status');
  const todayEl  = document.getElementById('today-count');
  const queueEl  = document.getElementById('queue-count');

  // Check queue size
  const { capture_queue: queue = [] } = await chrome.storage.local.get('capture_queue');
  queueEl.textContent = queue.length;

  // Check server & get today's count
  try {
    const today = new Date().toISOString().slice(0, 10);
    const resp = await fetch(`${API}/review/daily?date=${today}`, { signal: AbortSignal.timeout(2000) });
    if (!resp.ok) throw new Error();
    const data = await resp.json();
    todayEl.textContent = data.length;
    statusEl.textContent = '✓ 服务运行中';
    statusEl.className = 'status ok';
  } catch (_e) {
    todayEl.textContent = '—';
    statusEl.textContent = '✗ 服务未启动';
    statusEl.className = 'status err';
  }
}

init();
```

- [ ] **Step 5.4: 手动测试通用网页 + Popup**

1. 刷新 Chrome 扩展
2. 访问任意网页（如 `https://mp.weixin.qq.com/s/...`）
3. 访问 `http://localhost:8765/api/review/daily` → 确认有 `platform: "web"` 记录
4. 点击扩展图标 → 确认 Popup 显示正确的今日数量和服务状态

- [ ] **Step 5.5: Commit**

```bash
git add extension/content/generic.js extension/popup/
git commit -m "feat: generic DOM capture + popup UI"
```

---

## Task 6: 每日回顾 UI

**Files:**
- Create: `web/static/review.html`

**Interfaces:**
- Consumes:
  - `GET /api/review/daily?date=YYYY-MM-DD` → `list[{id, url, platform, title, captured_at, is_starred, platform_detail}]`
  - `GET /api/review/history` → `list[str]`
  - `PATCH /api/captures/{id}` body `{is_starred: bool}`
  - `DELETE /api/captures/{id}`
  - `POST /api/captures/bulk-delete` body `{ids: [...]}`

---

- [ ] **Step 6.1: 创建 `web/static/review.html`**

（整体风格与 `web/static/index.html` 一致：深色主题，`--accent: #ff2d55`）

```html
<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>每日回顾</title>
  <style>
    :root {
      --bg: #0f0f0f; --surface: #1a1a1a; --surface2: #242424;
      --border: #2e2e2e; --text: #e8e8e8; --dim: #888;
      --accent: #ff2d55; --accent-dim: rgba(255,45,85,.12);
      --green: #4caf50; --green-dim: rgba(76,175,80,.12);
    }
    * { box-sizing: border-box; margin: 0; padding: 0; }
    body { background: var(--bg); color: var(--text);
           font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
           min-height: 100vh; }

    /* ── header ── */
    header { padding: 14px 24px; border-bottom: 1px solid var(--border);
             display: flex; align-items: center; gap: 16px; position: sticky;
             top: 0; background: var(--bg); z-index: 50; flex-wrap: wrap; }
    header h1 { font-size: 15px; font-weight: 600; }
    #date-picker { background: var(--surface); border: 1px solid var(--border);
                   color: var(--text); padding: 5px 10px; border-radius: 6px;
                   font-size: 13px; cursor: pointer; }
    #total-badge { font-size: 12px; color: var(--dim); margin-left: auto; }

    /* ── tabs ── */
    .tabs { display: flex; gap: 6px; padding: 12px 24px;
            border-bottom: 1px solid var(--border); flex-wrap: wrap; }
    .tab { padding: 5px 14px; border-radius: 20px; font-size: 12px;
           cursor: pointer; border: 1px solid var(--border);
           background: transparent; color: var(--dim); transition: all .15s; }
    .tab.active { background: var(--accent); border-color: var(--accent);
                  color: #fff; }
    .tab:hover:not(.active) { border-color: var(--accent); color: var(--accent); }

    /* ── main ── */
    main { padding: 20px 24px; max-width: 1100px; margin: 0 auto; }
    .empty { text-align: center; padding: 80px 0; color: var(--dim); font-size: 14px; }

    /* ── bulk actions bar ── */
    .bulk-bar { display: flex; align-items: center; gap: 10px;
                margin-bottom: 16px; flex-wrap: wrap; }
    .btn { padding: 7px 14px; border-radius: 6px; font-size: 12px;
           cursor: pointer; border: 1px solid var(--border);
           background: var(--surface); color: var(--dim); transition: all .15s; }
    .btn:hover { border-color: var(--accent); color: var(--accent); }
    .btn.danger:hover { border-color: #f44336; color: #f44336; }
    #bulk-count { font-size: 12px; color: var(--dim); }

    /* ── card grid ── */
    .card-grid { display: grid;
                 grid-template-columns: repeat(auto-fill, minmax(260px, 1fr));
                 gap: 14px; }

    /* ── capture card ── */
    .card { background: var(--surface); border-radius: 10px;
            border: 1px solid var(--border); overflow: hidden;
            transition: border-color .15s; position: relative; }
    .card:hover { border-color: #444; }
    .card.starred { border-color: #f5a623; }
    .card.deleted { opacity: .4; pointer-events: none; }

    .card-img { width: 100%; height: 140px; object-fit: cover;
                background: var(--surface2); display: block; }
    .card-body { padding: 10px 12px 12px; }

    .card-platform { display: inline-block; font-size: 10px; padding: 2px 7px;
                     border-radius: 10px; margin-bottom: 6px; font-weight: 600; }
    .platform-xhs { background: var(--accent-dim); color: var(--accent); }
    .platform-web { background: var(--green-dim); color: var(--green); }

    .card-title { font-size: 13px; font-weight: 500; line-height: 1.45;
                  margin-bottom: 6px; display: -webkit-box;
                  -webkit-line-clamp: 2; -webkit-box-orient: vertical;
                  overflow: hidden; }
    .card-title a { color: inherit; text-decoration: none; }
    .card-title a:hover { color: var(--accent); }

    .card-meta { font-size: 11px; color: var(--dim); margin-bottom: 8px;
                 line-height: 1.5; }

    .card-actions { display: flex; gap: 8px; }
    .action-btn { flex: 1; padding: 5px 0; border-radius: 5px; font-size: 11px;
                  cursor: pointer; border: 1px solid var(--border);
                  background: transparent; color: var(--dim); transition: all .15s; }
    .action-btn:hover { border-color: var(--accent); color: var(--accent); }
    .action-btn.star-active { border-color: #f5a623; color: #f5a623; }
    .action-btn.del-btn:hover { border-color: #f44336; color: #f44336; }

    /* undo toast */
    #undo-toast { position: fixed; bottom: 20px; left: 50%;
                  transform: translateX(-50%); background: var(--surface2);
                  border: 1px solid var(--border); border-radius: 8px;
                  padding: 10px 20px; font-size: 13px; display: none;
                  align-items: center; gap: 12px; z-index: 999;
                  box-shadow: 0 4px 20px rgba(0,0,0,.5); }
    #undo-toast.show { display: flex; }
    #undo-btn { color: var(--accent); cursor: pointer; font-weight: 600; }
    #undo-btn:hover { text-decoration: underline; }
  </style>
</head>
<body>

<header>
  <h1>📚 每日回顾</h1>
  <select id="date-picker"></select>
  <span id="total-badge">共 0 条</span>
</header>

<div class="tabs" id="tabs">
  <button class="tab active" data-platform="all">全部</button>
  <button class="tab" data-platform="xhs">小红书</button>
  <button class="tab" data-platform="web">其他网页</button>
</div>

<main>
  <div class="bulk-bar">
    <button class="btn danger" id="clear-btn">清除今日未标星内容</button>
    <span id="bulk-count"></span>
  </div>
  <div id="card-grid" class="card-grid">
    <div class="empty">加载中…</div>
  </div>
</main>

<div id="undo-toast">
  <span id="undo-msg">已删除</span>
  <span id="undo-btn">撤销</span>
</div>

<script>
const API = '/api';
let allCaptures = [];
let activeTab = 'all';
let undoTimer = null;
let pendingDeleteId = null;

// ── init ──────────────────────────────────────────────────────────────────────

async function init() {
  await loadHistoryDates();
  const today = new Date().toISOString().slice(0, 10);
  document.getElementById('date-picker').value = today;
  await loadCaptures(today);
}

async function loadHistoryDates() {
  try {
    const dates = await apiFetch('/review/history');
    const sel = document.getElementById('date-picker');
    const today = new Date().toISOString().slice(0, 10);
    const all = dates.includes(today) ? dates : [today, ...dates];
    sel.innerHTML = all.map(d =>
      `<option value="${d}">${d}</option>`
    ).join('');
    sel.addEventListener('change', e => loadCaptures(e.target.value));
  } catch (_e) {}
}

async function loadCaptures(date) {
  try {
    allCaptures = await apiFetch(`/review/daily?date=${encodeURIComponent(date)}`);
    document.getElementById('total-badge').textContent = `共 ${allCaptures.length} 条`;
    renderGrid();
  } catch (_e) {
    document.getElementById('card-grid').innerHTML =
      '<div class="empty">无法连接本地服务，请确保 uvicorn 在运行</div>';
  }
}

// ── render ────────────────────────────────────────────────────────────────────

function renderGrid() {
  const filtered = activeTab === 'all'
    ? allCaptures
    : allCaptures.filter(c => c.platform === activeTab);

  const grid = document.getElementById('card-grid');
  if (filtered.length === 0) {
    grid.innerHTML = '<div class="empty">暂无记录</div>';
    return;
  }
  grid.innerHTML = filtered.map(cardHTML).join('');
  attachCardEvents();
}

function cardHTML(c) {
  const pd = c.platform_detail || {};
  const isXhs = c.platform === 'xhs';
  const images = isXhs ? (pd.images || []) : [];
  const imgSrc = images[0] || pd.og_image || '';

  const meta = isXhs
    ? `👤 ${pd.author_name || '—'} · ❤️ ${fmt(pd.likes)} · ⭐ ${fmt(pd.collects)}`
    : new URL(c.url).hostname;

  const time = c.captured_at.slice(11, 16);

  return `
    <div class="card ${c.is_starred ? 'starred' : ''}" data-id="${c.id}">
      ${imgSrc ? `<img class="card-img" src="${imgSrc}" loading="lazy" onerror="this.remove()">` : ''}
      <div class="card-body">
        <span class="card-platform platform-${c.platform}">
          ${isXhs ? '小红书' : '网页'}
        </span>
        <div class="card-title">
          <a href="${c.url}" target="_blank" rel="noopener">${esc(c.title || c.url)}</a>
        </div>
        <div class="card-meta">${esc(meta)} · ${time}</div>
        <div class="card-actions">
          <button class="action-btn star-btn ${c.is_starred ? 'star-active' : ''}"
                  data-id="${c.id}" data-starred="${c.is_starred}">
            ${c.is_starred ? '★ 已标星' : '☆ 标星'}
          </button>
          <button class="action-btn del-btn" data-id="${c.id}">🗑 删除</button>
        </div>
      </div>
    </div>`;
}

function attachCardEvents() {
  document.querySelectorAll('.star-btn').forEach(btn => {
    btn.addEventListener('click', async e => {
      e.stopPropagation();
      const id = Number(btn.dataset.id);
      const nowStarred = btn.dataset.starred === '1' || btn.dataset.starred === 'true';
      await apiFetch(`/captures/${id}`, 'PATCH', { is_starred: !nowStarred });
      const cap = allCaptures.find(c => c.id === id);
      if (cap) cap.is_starred = nowStarred ? 0 : 1;
      renderGrid();
    });
  });

  document.querySelectorAll('.del-btn').forEach(btn => {
    btn.addEventListener('click', async e => {
      e.stopPropagation();
      const id = Number(btn.dataset.id);
      await apiFetch(`/captures/${id}`, 'DELETE');
      pendingDeleteId = id;
      allCaptures = allCaptures.filter(c => c.id !== id);
      renderGrid();
      showUndo(`已删除 1 条`, () => {
        // Undo: re-fetch current date
        loadCaptures(document.getElementById('date-picker').value);
      });
    });
  });
}

// ── tabs ──────────────────────────────────────────────────────────────────────

document.getElementById('tabs').addEventListener('click', e => {
  const btn = e.target.closest('.tab');
  if (!btn) return;
  document.querySelectorAll('.tab').forEach(t => t.classList.remove('active'));
  btn.classList.add('active');
  activeTab = btn.dataset.platform;
  renderGrid();
});

// ── bulk clear ────────────────────────────────────────────────────────────────

document.getElementById('clear-btn').addEventListener('click', async () => {
  const unstarred = allCaptures.filter(c => !c.is_starred).map(c => c.id);
  if (unstarred.length === 0) return;
  if (!confirm(`清除今日 ${unstarred.length} 条未标星内容？`)) return;
  await apiFetch('/captures/bulk-delete', 'POST', { ids: unstarred });
  allCaptures = allCaptures.filter(c => c.is_starred);
  renderGrid();
  document.getElementById('total-badge').textContent = `共 ${allCaptures.length} 条`;
});

// ── undo toast ────────────────────────────────────────────────────────────────

function showUndo(msg, onUndo) {
  clearTimeout(undoTimer);
  document.getElementById('undo-msg').textContent = msg;
  const toast = document.getElementById('undo-toast');
  toast.classList.add('show');
  const undoBtn = document.getElementById('undo-btn');
  undoBtn.onclick = () => {
    clearTimeout(undoTimer);
    toast.classList.remove('show');
    onUndo();
  };
  undoTimer = setTimeout(() => toast.classList.remove('show'), 4000);
}

// ── helpers ───────────────────────────────────────────────────────────────────

async function apiFetch(path, method = 'GET', body = null) {
  const opts = { method, headers: {} };
  if (body) {
    opts.headers['Content-Type'] = 'application/json';
    opts.body = JSON.stringify(body);
  }
  const resp = await fetch(API + path, opts);
  if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
  return resp.json();
}

function fmt(n) {
  if (!n) return '0';
  if (n >= 10000) return (n / 10000).toFixed(1) + '万';
  return String(n);
}

function esc(s) {
  return String(s || '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

init();
</script>
</body>
</html>
```

- [ ] **Step 6.2: 手动端到端测试**

1. 启动服务：
   ```bash
   .venv/bin/uvicorn web.server:app --host 127.0.0.1 --port 8765 --reload
   ```
2. 打开 `http://localhost:8765/review`
3. 确认页面正常显示今日采集记录
4. 测试标星 → 刷新 → 确认星标保留
5. 测试删除 → 确认卡片消失 + 出现撤销 Toast
6. 测试「清除今日未标星」→ 确认只保留标星内容

- [ ] **Step 6.3: 运行全部测试**

```bash
.venv/bin/pytest tests/test_capture_storage.py tests/test_capture_api.py -v
```

预期：全部 `PASSED`

- [ ] **Step 6.4: Final Commit**

```bash
git add web/static/review.html
git commit -m "feat: daily review UI (star / delete / bulk clear)"
```

---

## 验收清单

完成所有 Task 后，按以下步骤做一次完整验收：

```bash
# 1. 运行全部测试
.venv/bin/pytest tests/test_capture_storage.py tests/test_capture_api.py -v

# 2. 启动服务
.venv/bin/uvicorn web.server:app --host 127.0.0.1 --port 8765

# 3. 在 chrome://extensions/ 加载 extension/ 目录
# 4. 浏览小红书 → 搜索 → 查看 http://localhost:8765/review
# 5. 浏览任意其他网页 → 查看 review 页面
# 6. 测试标星、删除、批量清除
```
