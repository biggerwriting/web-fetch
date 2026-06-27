# History Browser Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 被动采集用户浏览小红书时的帖子全文、评论、作者主页，并在新页面 `/history` 以横向列表 + Modal 详情展示。

**Architecture:** 扩展 xhs-main.js 拦截 4 个新 XHS API，数据通过现有 postMessage 管道送达 FastAPI；新增 3 张 SQLite 表和 `web/history_api.py`；新增独立前端页面 `history.html`。

**Tech Stack:** Python 3.12+, FastAPI, SQLite, JavaScript ES2022, Chrome Extension MV3

## Global Constraints

- 新增 DB 函数全部写在 `storage.py` 末尾，跟随现有风格（`_connect()`, `row_factory = sqlite3.Row`）
- 前端使用原生 JS + CSS，不引入任何外部库（与现有 review.html 一致）
- 所有 fetch/postMessage 错误静默跳过（`.catch(() => {})`）
- XHS API 路径基于推断，测试时按实际抓包调整
- 图片复用现有 image_cache 管道，不在本 feature 处理
- 测试文件在模块顶部设置 `storage.DB_PATH = Path(tmp_dir) / "test_history.db"`

---

## File Map

| 文件 | 操作 | 职责 |
|---|---|---|
| `storage.py` | 改 | 新增 3 表 + 9 个 CRUD/查询函数 |
| `web/history_api.py` | 新建 | 8 个 REST 端点（4 POST + 4 GET） |
| `web/server.py` | 改 | 注册 history_api router；添加 `/history` 路由 |
| `extension/content/xhs-main.js` | 改 | 4 个新 URL pattern + 4 个提取函数 |
| `extension/content/xhs-bridge.js` | 改 | 转发 4 种新消息类型 |
| `extension/background/service-worker.js` | 改 | 处理 4 种新消息，POST 到对应端点 |
| `web/static/history.html` | 新建 | 完整前端（搜索、日期、列表、Modal） |
| `tests/test_history_api.py` | 新建 | storage + API 端点测试 |

---

### Task 1: storage.py — 3 张新表与 CRUD

**Files:**
- Modify: `storage.py`
- Test: `tests/test_history_api.py`

**Interfaces:**
- Produces:
  - `upsert_note_detail(note: dict) -> None`
  - `save_note_comments(note_id: str, comments: list[dict]) -> None`
  - `upsert_profile(profile: dict) -> None`
  - `search_note_details(q: str, date: str, limit: int, offset: int) -> list[dict]`
  - `get_note_detail_full(note_id: str) -> dict`
  - `list_profiles() -> list[dict]`
  - `get_profile(user_id: str) -> dict`
  - `update_profile_posts(user_id: str, posts: list[dict]) -> None`

---

- [ ] **Step 1: 创建测试文件，写 storage 层失败测试**

新建 `tests/test_history_api.py`：

```python
"""Tests for history browser storage and API."""
import sys
import tempfile
from pathlib import Path

tmp_dir = tempfile.mkdtemp()

sys.path.insert(0, str(Path(__file__).parent.parent))
import storage
storage.DB_PATH = Path(tmp_dir) / "test_history.db"

from fastapi.testclient import TestClient
from web.server import app

client = TestClient(app)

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
    ids = [r["note_id"] for r in results]
    assert "note001" in ids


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
```

- [ ] **Step 2: 运行，确认失败**

```bash
cd /Users/tongqianwen/ExpProjects/learn/web-fetch
.venv/bin/pytest tests/test_history_api.py -k "storage or upsert or save_note or get_profile or list_profiles or search" -v 2>&1 | tail -15
```

预期：`AttributeError: module 'storage' has no attribute 'upsert_note_detail'`

- [ ] **Step 3: 在 `storage.py` 末尾追加完整实现**

```python
# ═══════════════════════════════════════════════════════════════════════════════
# History Browser — 浏览历史存储
# ═══════════════════════════════════════════════════════════════════════════════

def _init_history_tables() -> None:
    with _connect() as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS xhs_note_details (
                note_id        TEXT PRIMARY KEY,
                title          TEXT NOT NULL DEFAULT '',
                full_content   TEXT NOT NULL DEFAULT '',
                images         TEXT NOT NULL DEFAULT '[]',
                video_url      TEXT,
                author_id      TEXT NOT NULL DEFAULT '',
                author_name    TEXT NOT NULL DEFAULT '',
                likes          INTEGER NOT NULL DEFAULT 0,
                collects       INTEGER NOT NULL DEFAULT 0,
                comments_count INTEGER NOT NULL DEFAULT 0,
                tags           TEXT NOT NULL DEFAULT '[]',
                captured_at    TEXT NOT NULL DEFAULT '',
                source_url     TEXT NOT NULL DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS xhs_note_comments (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                note_id       TEXT NOT NULL,
                author_name   TEXT NOT NULL DEFAULT '',
                author_avatar TEXT NOT NULL DEFAULT '',
                content       TEXT NOT NULL DEFAULT '',
                likes         INTEGER NOT NULL DEFAULT 0,
                created_at    TEXT NOT NULL DEFAULT '',
                captured_at   TEXT NOT NULL DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS xhs_profiles (
                user_id     TEXT PRIMARY KEY,
                nickname    TEXT NOT NULL DEFAULT '',
                avatar_url  TEXT NOT NULL DEFAULT '',
                bio         TEXT NOT NULL DEFAULT '',
                fans        INTEGER NOT NULL DEFAULT 0,
                following   INTEGER NOT NULL DEFAULT 0,
                posts       TEXT NOT NULL DEFAULT '[]',
                captured_at TEXT NOT NULL DEFAULT ''
            );
        """)


def upsert_note_detail(note: dict) -> None:
    """Insert or replace a note detail record."""
    _init_history_tables()
    from datetime import datetime
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO xhs_note_details
                (note_id, title, full_content, images, video_url,
                 author_id, author_name, likes, collects, comments_count,
                 tags, captured_at, source_url)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(note_id) DO UPDATE SET
                title          = excluded.title,
                full_content   = excluded.full_content,
                images         = excluded.images,
                video_url      = excluded.video_url,
                author_id      = excluded.author_id,
                author_name    = excluded.author_name,
                likes          = excluded.likes,
                collects       = excluded.collects,
                comments_count = excluded.comments_count,
                tags           = excluded.tags,
                captured_at    = excluded.captured_at,
                source_url     = excluded.source_url
            """,
            (
                note["note_id"],
                note.get("title", ""),
                note.get("full_content", ""),
                json.dumps(note.get("images") or [], ensure_ascii=False),
                note.get("video_url"),
                note.get("author_id", ""),
                note.get("author_name", ""),
                note.get("likes", 0),
                note.get("collects", 0),
                note.get("comments_count", 0),
                json.dumps(note.get("tags") or [], ensure_ascii=False),
                datetime.now().isoformat(timespec="seconds"),
                note.get("source_url", ""),
            ),
        )


def save_note_comments(note_id: str, comments: list[dict]) -> None:
    """Replace all comments for a note (DELETE + INSERT)."""
    _init_history_tables()
    from datetime import datetime
    captured_at = datetime.now().isoformat(timespec="seconds")
    with _connect() as conn:
        conn.execute("DELETE FROM xhs_note_comments WHERE note_id = ?", (note_id,))
        conn.executemany(
            """
            INSERT INTO xhs_note_comments
                (note_id, author_name, author_avatar, content, likes, created_at, captured_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    note_id,
                    c.get("author_name", ""),
                    c.get("author_avatar", ""),
                    c.get("content", ""),
                    c.get("likes", 0),
                    c.get("created_at", ""),
                    captured_at,
                )
                for c in comments
            ],
        )


def upsert_profile(profile: dict) -> None:
    """Insert or replace an author profile."""
    _init_history_tables()
    from datetime import datetime
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO xhs_profiles
                (user_id, nickname, avatar_url, bio, fans, following, posts, captured_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                nickname    = excluded.nickname,
                avatar_url  = excluded.avatar_url,
                bio         = excluded.bio,
                fans        = excluded.fans,
                following   = excluded.following,
                posts       = excluded.posts,
                captured_at = excluded.captured_at
            """,
            (
                profile["user_id"],
                profile.get("nickname", ""),
                profile.get("avatar_url", ""),
                profile.get("bio", ""),
                profile.get("fans", 0),
                profile.get("following", 0),
                json.dumps(profile.get("posts") or [], ensure_ascii=False),
                datetime.now().isoformat(timespec="seconds"),
            ),
        )


def search_note_details(
    q: str = "", date: str = "", limit: int = 50, offset: int = 0
) -> list[dict]:
    """
    Search note details with optional keyword (title/full_content/author_name)
    and date (YYYY-MM-DD) filter. Returns newest-first.
    """
    _init_history_tables()
    conditions = []
    params: list = []

    if q:
        conditions.append(
            "(title LIKE ? OR full_content LIKE ? OR author_name LIKE ?)"
        )
        like = f"%{q}%"
        params.extend([like, like, like])

    if date:
        conditions.append("captured_at LIKE ?")
        params.append(f"{date}%")

    where = ("WHERE " + " AND ".join(conditions)) if conditions else ""
    params.extend([limit, offset])

    with _connect() as conn:
        rows = conn.execute(
            f"""
            SELECT note_id, title, full_content, images, author_id, author_name,
                   likes, collects, comments_count, tags, captured_at, source_url
            FROM xhs_note_details
            {where}
            ORDER BY captured_at DESC
            LIMIT ? OFFSET ?
            """,
            params,
        ).fetchall()

    result = []
    for row in rows:
        r = dict(row)
        r["images"] = json.loads(r.get("images") or "[]")
        r["tags"] = json.loads(r.get("tags") or "[]")
        result.append(r)
    return result


def get_note_detail_full(note_id: str) -> dict:
    """Return note detail + comments. Empty dict if not found."""
    _init_history_tables()
    with _connect() as conn:
        note_row = conn.execute(
            "SELECT * FROM xhs_note_details WHERE note_id = ?", (note_id,)
        ).fetchone()
        if not note_row:
            return {}
        note = dict(note_row)
        note["images"] = json.loads(note.get("images") or "[]")
        note["tags"] = json.loads(note.get("tags") or "[]")

        comment_rows = conn.execute(
            "SELECT * FROM xhs_note_comments WHERE note_id = ? ORDER BY id",
            (note_id,),
        ).fetchall()

    return {"note": note, "comments": [dict(r) for r in comment_rows]}


def list_profiles() -> list[dict]:
    """Return all captured author profiles, newest-first."""
    _init_history_tables()
    with _connect() as conn:
        rows = conn.execute(
            "SELECT * FROM xhs_profiles ORDER BY captured_at DESC"
        ).fetchall()
    result = []
    for row in rows:
        r = dict(row)
        r["posts"] = json.loads(r.get("posts") or "[]")
        result.append(r)
    return result


def get_profile(user_id: str) -> dict:
    """Return one profile. Empty dict if not found."""
    _init_history_tables()
    with _connect() as conn:
        row = conn.execute(
            "SELECT * FROM xhs_profiles WHERE user_id = ?", (user_id,)
        ).fetchone()
    if not row:
        return {}
    r = dict(row)
    r["posts"] = json.loads(r.get("posts") or "[]")
    return r


def update_profile_posts(user_id: str, posts: list[dict]) -> None:
    """Update only the posts field for an existing profile. No-op if not found."""
    _init_history_tables()
    with _connect() as conn:
        conn.execute(
            "UPDATE xhs_profiles SET posts = ? WHERE user_id = ?",
            (json.dumps(posts, ensure_ascii=False), user_id),
        )
```

- [ ] **Step 4: 运行 storage 测试，确认通过**

```bash
.venv/bin/pytest tests/test_history_api.py::test_upsert_note_detail_and_search \
  tests/test_history_api.py::test_search_by_keyword \
  tests/test_history_api.py::test_save_note_comments_and_get_detail \
  tests/test_history_api.py::test_save_note_comments_replaces_old \
  tests/test_history_api.py::test_upsert_profile_and_list \
  tests/test_history_api.py::test_get_profile \
  tests/test_history_api.py::test_get_note_detail_full_not_found -v
```

预期：7 passed

- [ ] **Step 5: Commit**

```bash
git add storage.py tests/test_history_api.py
git commit -m "feat: history tables and CRUD (note_details, note_comments, profiles)"
```

---

### Task 2: web/history_api.py — REST 端点

**Files:**
- Create: `web/history_api.py`
- Modify: `tests/test_history_api.py`（追加 API 测试）

**Interfaces:**
- Consumes: `storage.upsert_note_detail`, `storage.save_note_comments`, `storage.upsert_profile`, `storage.update_profile_posts`, `storage.search_note_details`, `storage.get_note_detail_full`, `storage.list_profiles`, `storage.get_profile`
- Produces:
  - `POST /api/history/note-detail` → `{"status": "ok"}`
  - `POST /api/history/comments` → `{"status": "ok", "count": N}`
  - `POST /api/history/profile` → `{"status": "ok"}`
  - `POST /api/history/profile-posts` → `{"status": "ok"}` （仅更新 posts 字段，不覆盖 profile 其他信息）
  - `GET /api/history/notes?q=&date=&limit=&offset=` → `list[dict]`
  - `GET /api/history/note/{note_id}` → `dict`
  - `GET /api/history/profiles` → `list[dict]`
  - `GET /api/history/profile/{user_id}` → `dict`

---

- [ ] **Step 1: 追加 API 测试到 `tests/test_history_api.py`**

在文件末尾追加：

```python
# ── Task 2: API endpoints ──────────────────────────────────────────────────────

NOTE_DETAIL_PAYLOAD = {
    "note_id": "api_note001",
    "title": "API测试帖子",
    "full_content": "API测试完整正文",
    "images": ["https://cdn.xhscdn.com/api.jpg"],
    "video_url": None,
    "author_id": "api_user001",
    "author_name": "API作者",
    "likes": 888,
    "collects": 444,
    "comments_count": 22,
    "tags": ["API", "测试"],
    "source_url": "https://www.xiaohongshu.com/explore/api_note001",
}

COMMENTS_PAYLOAD = {
    "note_id": "api_note001",
    "comments": [
        {"author_name": "评论A", "author_avatar": "", "content": "很棒", "likes": 3, "created_at": ""},
    ],
}

PROFILE_PAYLOAD = {
    "user_id": "api_user001",
    "nickname": "API作者",
    "avatar_url": "",
    "bio": "简介",
    "fans": 1000,
    "following": 50,
    "posts": [{"note_id": "api_note001", "title": "API测试帖子", "cover_url": "", "likes": 888, "collects": 444}],
}


def test_post_note_detail():
    resp = client.post("/api/history/note-detail", json=NOTE_DETAIL_PAYLOAD)
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


def test_post_comments():
    resp = client.post("/api/history/comments", json=COMMENTS_PAYLOAD)
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert data["count"] == 1


def test_post_profile():
    resp = client.post("/api/history/profile", json=PROFILE_PAYLOAD)
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


def test_get_history_notes():
    client.post("/api/history/note-detail", json=NOTE_DETAIL_PAYLOAD)
    resp = client.get("/api/history/notes", params={"q": "API测试", "limit": 10})
    assert resp.status_code == 200
    data = resp.json()
    assert isinstance(data, list)
    assert any(n["note_id"] == "api_note001" for n in data)


def test_get_history_note_detail():
    client.post("/api/history/note-detail", json=NOTE_DETAIL_PAYLOAD)
    client.post("/api/history/comments", json=COMMENTS_PAYLOAD)
    resp = client.get("/api/history/note/api_note001")
    assert resp.status_code == 200
    data = resp.json()
    assert data["note"]["note_id"] == "api_note001"
    assert len(data["comments"]) >= 1


def test_get_history_note_not_found():
    resp = client.get("/api/history/note/nonexistent_xyz")
    assert resp.status_code == 404


def test_get_history_profiles():
    client.post("/api/history/profile", json=PROFILE_PAYLOAD)
    resp = client.get("/api/history/profiles")
    assert resp.status_code == 200
    data = resp.json()
    assert any(p["user_id"] == "api_user001" for p in data)


def test_get_history_profile():
    client.post("/api/history/profile", json=PROFILE_PAYLOAD)
    resp = client.get("/api/history/profile/api_user001")
    assert resp.status_code == 200
    data = resp.json()
    assert data["nickname"] == "API作者"
    assert isinstance(data["posts"], list)


def test_get_history_profile_not_found():
    resp = client.get("/api/history/profile/user_nonexistent_xyz")
    assert resp.status_code == 404
```

- [ ] **Step 2: 运行，确认失败**

```bash
.venv/bin/pytest tests/test_history_api.py -k "post_note or post_comment or post_profile or get_history" -v 2>&1 | tail -10
```

预期：404（端点不存在）

- [ ] **Step 3: 新建 `web/history_api.py`**

```python
"""
web/history_api.py — History browser API endpoints.

Routes:
  POST /api/history/note-detail   → save note detail (from extension)
  POST /api/history/comments      → save note comments (from extension)
  POST /api/history/profile       → save author profile (from extension)
  GET  /api/history/notes         → search/list note details
  GET  /api/history/note/{id}     → note detail + comments
  GET  /api/history/profiles      → list captured profiles
  GET  /api/history/profile/{id}  → one profile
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


class ProfilePostsIn(BaseModel):
    user_id: str
    posts: list[Any]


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
```

- [ ] **Step 4: 运行，确认通过**

```bash
.venv/bin/pytest tests/test_history_api.py -k "post_note or post_comment or post_profile or get_history" -v 2>&1 | tail -15
```

预期：9 passed

- [ ] **Step 5: 全量测试无回归**

```bash
.venv/bin/pytest tests/ -v 2>&1 | tail -5
```

预期：全部 passed

- [ ] **Step 6: Commit**

```bash
git add web/history_api.py tests/test_history_api.py
git commit -m "feat: history_api.py — 7 REST endpoints for history browser"
```

---

### Task 3: web/server.py — 注册路由 + /history 页面

**Files:**
- Modify: `web/server.py`

**Interfaces:**
- Consumes: `web/history_api.py` router
- Produces: `GET /history` 返回 `history.html`；所有 `/api/history/...` 路由可用

---

- [ ] **Step 1: 修改 `web/server.py`**

在 `from web.capture_api import router as capture_router` 后追加：

```python
from web.history_api import router as history_router
```

在 `app.include_router(capture_router, prefix="/api")` 后追加：

```python
app.include_router(history_router, prefix="/api")
```

在 `review()` 函数后追加：

```python
@app.get("/history")
def history() -> FileResponse:
    """Serve the history browser SPA."""
    return FileResponse(str(_STATIC_DIR / "history.html"))
```

- [ ] **Step 2: 全量测试**

```bash
.venv/bin/pytest tests/ -v 2>&1 | tail -5
```

预期：全部 passed

- [ ] **Step 3: Commit**

```bash
git add web/server.py
git commit -m "feat: register history_api router and /history route"
```

---

### Task 4: xhs-main.js — 4 个新 API 拦截

**Files:**
- Modify: `extension/content/xhs-main.js`

**Interfaces:**
- Produces:
  - `window.postMessage({ __xhsNoteDetail: true, note }, '*')`
  - `window.postMessage({ __xhsComments: true, note_id, comments }, '*')`
  - `window.postMessage({ __xhsProfile: true, profile }, '*')`
  - `window.postMessage({ __xhsUserPosts: true, user_id, posts }, '*')`

---

- [ ] **Step 1: 在现有 `XHS_API_PATTERNS` 之后追加新 pattern 常量**

在 `xhs-main.js` 中，找到：

```js
const XHS_API_PATTERNS = [
  '/api/sns/web/v1/search/notes',
  '/api/sns/web/v4/note/feed',
  '/api/sns/web/v1/homefeed',
];
```

其后追加：

```js
// ── 新增：帖子详情 / 评论 / 主页 ─────────────────────────────────────────────

const XHS_DETAIL_PATTERNS   = ['/api/sns/web/v1/feed'];
const XHS_COMMENT_PATTERNS  = ['/api/sns/web/v2/comment/page'];
const XHS_PROFILE_PATTERNS  = ['/api/sns/web/v1/user/otherinfo'];
const XHS_USERPOSTS_PATTERNS= ['/api/sns/web/v2/user/posted'];

function isDetailUrl(url)   { return XHS_DETAIL_PATTERNS.some(p => url.includes(p)); }
function isCommentUrl(url)  { return XHS_COMMENT_PATTERNS.some(p => url.includes(p)); }
function isProfileUrl(url)  { return XHS_PROFILE_PATTERNS.some(p => url.includes(p)); }
function isUserPostsUrl(url){ return XHS_USERPOSTS_PATTERNS.some(p => url.includes(p)); }
```

- [ ] **Step 2: 追加 4 个提取函数**

在 `extractNotes` 函数之后（`// ── intercept window.fetch` 注释之前）追加：

```js
// ── extract note detail (full content) ───────────────────────────────────────

function extractNoteDetail(data, sourceUrl) {
  // Support both single-item and list response structures
  const items = data?.data?.items || data?.items || [];
  const single = data?.data?.note_card ? [{ note_card: data.data.note_card, id: data.data.note_id }] : [];
  const all = items.length > 0 ? items : single;

  for (const item of all) {
    const card = item.note_card || item;
    const note_id = String(item.id || card.note_id || card.id || '');
    if (!note_id) continue;

    const images = [];
    for (const img of card.image_list || []) {
      const info = (img.info_list || []).find(i => i.image_scene === 'WB_DFT');
      if (info?.url) images.push(info.url);
      else if (img.url) images.push(img.url);
    }
    if (images.length === 0) {
      const cover = card.cover || {};
      const cu = cover.url_default || cover.url_pre || '';
      if (cu) images.push(cu);
    }

    let video_url = null;
    const h264 = card.video?.media?.stream?.h264?.[0];
    if (h264) video_url = h264.master_url || h264.backup_urls?.[0] || null;

    const interact = card.interact_info || {};
    const _get = (obj, ...keys) => { for (const k of keys) if (k in obj) return obj[k]; };
    const user = card.user || {};

    const note = {
      note_id,
      title:          card.display_title || card.title || '',
      full_content:   card.desc || '',
      images,
      video_url,
      author_id:      user.user_id || '',
      author_name:    user.nickname || user.nick_name || '',
      likes:          parseCount(_get(interact, 'liked_count', 'like_count')),
      collects:       parseCount(_get(interact, 'collected_count', 'collect_count')),
      comments_count: parseCount(_get(interact, 'comment_count', 'comments_count')),
      tags:           (card.tag_list || []).map(t => t.name).filter(Boolean),
      source_url:     sourceUrl || `https://www.xiaohongshu.com/explore/${note_id}`,
    };

    if (note.full_content || note.title) {
      window.postMessage({ __xhsNoteDetail: true, note }, '*');
      // Queue images for caching via existing PerformanceObserver pipeline
      for (const imgUrl of images) {
        if (imgUrl) pendingImageUrls.set(imgUrl, note_id);
      }
    }
  }
}

// ── extract comments ──────────────────────────────────────────────────────────

function extractComments(data) {
  const note_id = data?.data?.note_id || data?.note_id || '';
  const rawComments = data?.data?.comments || data?.comments || [];
  if (!note_id || rawComments.length === 0) return;

  const comments = rawComments.map(c => ({
    author_name:   c.user_info?.nickname || c.user?.nickname || '',
    author_avatar: c.user_info?.image    || c.user?.image    || '',
    content:       c.content || '',
    likes:         parseCount(c.like_count),
    created_at:    c.create_time
      ? new Date(Number(c.create_time) * 1000).toISOString()
      : '',
  }));

  window.postMessage({ __xhsComments: true, note_id, comments }, '*');
}

// ── extract user profile ──────────────────────────────────────────────────────

function extractUserProfile(data) {
  const basic = data?.data?.basic_info || data?.data || {};
  const interactions = data?.data?.interactions || [];

  const fansObj     = interactions.find(i => i.type === 'fans');
  const followsObj  = interactions.find(i => i.type === 'follows');

  const profile = {
    user_id:    basic.red_id   || basic.userid || basic.user_id || '',
    nickname:   basic.nickname || '',
    avatar_url: basic.imageb   || basic.images || basic.avatar  || '',
    bio:        basic.desc     || basic.bio    || '',
    fans:       parseCount(fansObj?.count    || fansObj?.value    || 0),
    following:  parseCount(followsObj?.count || followsObj?.value || 0),
  };

  if (profile.user_id) {
    window.postMessage({ __xhsProfile: true, profile }, '*');
  }
}

// ── extract user posts (from profile page) ────────────────────────────────────

function extractUserPosts(data, sourceUrl) {
  const notes = data?.data?.notes || data?.notes || [];
  if (notes.length === 0) return;

  // Try to extract user_id from the source URL query string (?user_id=xxx)
  let user_id = '';
  try {
    const u = new URL(sourceUrl);
    user_id = u.searchParams.get('user_id') || u.searchParams.get('target_user_id') || '';
  } catch (_) {}

  const posts = notes.map(n => ({
    note_id:   n.note_id || n.id || '',
    title:     n.display_title || n.title || '',
    cover_url: n.cover?.url_default || n.cover?.url_pre || '',
    likes:     parseCount(n.interact_info?.liked_count    || n.interact_info?.like_count),
    collects:  parseCount(n.interact_info?.collected_count || n.interact_info?.collect_count),
  })).filter(p => p.note_id);

  if (posts.length > 0) {
    window.postMessage({ __xhsUserPosts: true, user_id, posts }, '*');
  }
}
```

- [ ] **Step 3: 修改 fetch 拦截，追加新 URL 处理**

在现有 `if (isXhsApiUrl(url)) { ... }` 块之后，追加：

```js
  if (isDetailUrl(url)) {
    response.clone().json().then(data => extractNoteDetail(data, url)).catch(() => {});
  }
  if (isCommentUrl(url)) {
    response.clone().json().then(data => extractComments(data)).catch(() => {});
  }
  if (isProfileUrl(url)) {
    response.clone().json().then(data => extractUserProfile(data)).catch(() => {});
  }
  if (isUserPostsUrl(url)) {
    response.clone().json().then(data => extractUserPosts(data, url)).catch(() => {});
  }
```

具体位置：在 `window.fetch = async function (...args) {` 函数体内，现有 `if (isXhsApiUrl(url)) { ... }` 块结束后，`return response;` 之前。

- [ ] **Step 4: 修改 XHR 拦截，追加新 URL 处理**

在 `XMLHttpRequest.prototype.send` 的 `this.addEventListener('load', ...)` 回调内，现有 `if (this.__xhs_url && isXhsApiUrl(this.__xhs_url)) { ... }` 之后追加：

```js
      if (this.__xhs_url && isDetailUrl(this.__xhs_url)) {
        try { extractNoteDetail(JSON.parse(this.responseText), this.__xhs_url); } catch (_e) {}
      }
      if (this.__xhs_url && isCommentUrl(this.__xhs_url)) {
        try { extractComments(JSON.parse(this.responseText)); } catch (_e) {}
      }
      if (this.__xhs_url && isProfileUrl(this.__xhs_url)) {
        try { extractUserProfile(JSON.parse(this.responseText)); } catch (_e) {}
      }
      if (this.__xhs_url && isUserPostsUrl(this.__xhs_url)) {
        try { extractUserPosts(JSON.parse(this.responseText), this.__xhs_url); } catch (_e) {}
      }
```

- [ ] **Step 5: Commit**

```bash
git add extension/content/xhs-main.js
git commit -m "feat: xhs-main.js intercept note detail / comments / profile / user posts"
```

---

### Task 5: xhs-bridge.js + service-worker.js — 新消息管道

**Files:**
- Modify: `extension/content/xhs-bridge.js`
- Modify: `extension/background/service-worker.js`

**Interfaces:**
- Consumes: `window.postMessage` with `__xhsNoteDetail`, `__xhsComments`, `__xhsProfile`, `__xhsUserPosts`
- Produces: 4 POST calls to `localhost:8765/api/history/...`

---

- [ ] **Step 1: 修改 `xhs-bridge.js`，追加 4 种新消息转发**

在现有 `__xhsImgBlob` handler 之后（`}); ` 结束前），追加：

```js
  if (event.data?.__xhsNoteDetail) {
    chrome.runtime.sendMessage({
      type:    'NOTE_DETAIL',
      note:    event.data.note,
    });
    return;
  }

  if (event.data?.__xhsComments) {
    chrome.runtime.sendMessage({
      type:     'COMMENTS',
      note_id:  event.data.note_id,
      comments: event.data.comments,
    });
    return;
  }

  if (event.data?.__xhsProfile) {
    chrome.runtime.sendMessage({
      type:    'PROFILE',
      profile: event.data.profile,
    });
    return;
  }

  if (event.data?.__xhsUserPosts) {
    chrome.runtime.sendMessage({
      type:    'USER_POSTS',
      user_id: event.data.user_id,
      posts:   event.data.posts,
    });
    return;
  }
```

- [ ] **Step 2: 修改 `service-worker.js`，追加 4 种消息处理**

在现有 `if (msg.type === 'IMG_BLOB') { ... }` 块之后追加：

```js
  if (msg.type === 'NOTE_DETAIL') {
    sendHistoryData('/api/history/note-detail', msg.note).catch(() => {});
    return false;
  }

  if (msg.type === 'COMMENTS') {
    sendHistoryData('/api/history/comments', {
      note_id:  msg.note_id,
      comments: msg.comments,
    }).catch(() => {});
    return false;
  }

  if (msg.type === 'PROFILE') {
    sendHistoryData('/api/history/profile', msg.profile).catch(() => {});
    return false;
  }

  if (msg.type === 'USER_POSTS') {
    // Update only the posts field — don't overwrite profile info
    if (msg.user_id) {
      sendHistoryData('/api/history/profile-posts', {
        user_id: msg.user_id,
        posts:   msg.posts,
      }).catch(() => {});
    }
    return false;
  }
```

在 `sendImageBlob` 函数之后追加：

```js
// ── send history data to FastAPI ──────────────────────────────────────────────

async function sendHistoryData(path, payload) {
  await fetch(`${API_BASE}${path}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}
```

- [ ] **Step 3: 全量测试**

```bash
.venv/bin/pytest tests/ -v 2>&1 | tail -5
```

预期：全部 passed

- [ ] **Step 4: Commit**

```bash
git add extension/content/xhs-bridge.js extension/background/service-worker.js
git commit -m "feat: extension bridge + SW pipeline for NOTE_DETAIL / COMMENTS / PROFILE / USER_POSTS"
```

---

### Task 6: web/static/history.html — 完整前端页面

**Files:**
- Create: `web/static/history.html`

**Interfaces:**
- Consumes: `GET /api/history/notes`, `GET /api/history/note/{id}`, `GET /api/history/profiles`, `GET /api/history/profile/{id}`

---

- [ ] **Step 1: 新建 `web/static/history.html`**

```html
<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>浏览历史</title>
  <style>
    :root {
      --bg: #0f0f0f; --surface: #1a1a1a; --surface2: #242424;
      --border: #2e2e2e; --text: #e8e8e8; --dim: #888;
      --accent: #ff2d55; --accent-dim: rgba(255,45,85,.12);
    }
    * { box-sizing: border-box; margin: 0; padding: 0; }
    body { background: var(--bg); color: var(--text);
           font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
           min-height: 100vh; }

    /* ── header ── */
    header { padding: 12px 24px; border-bottom: 1px solid var(--border);
             display: flex; align-items: center; gap: 12px;
             position: sticky; top: 0; background: var(--bg); z-index: 50; flex-wrap: wrap; }
    header h1 { font-size: 15px; font-weight: 600; white-space: nowrap; }
    #search-input { flex: 1; min-width: 160px; background: var(--surface);
                    border: 1px solid var(--border); color: var(--text);
                    padding: 6px 12px; border-radius: 6px; font-size: 13px; }
    #search-input:focus { outline: none; border-color: var(--accent); }
    #date-input { background: var(--surface); border: 1px solid var(--border);
                  color: var(--text); padding: 6px 10px; border-radius: 6px;
                  font-size: 13px; }
    .tabs { display: flex; gap: 4px; }
    .tab { padding: 5px 14px; border-radius: 20px; font-size: 12px;
           cursor: pointer; border: 1px solid var(--border);
           background: transparent; color: var(--dim); }
    .tab.active { background: var(--accent); border-color: var(--accent); color: #fff; }
    #total-badge { font-size: 12px; color: var(--dim); margin-left: auto; white-space: nowrap; }

    /* ── list ── */
    main { padding: 16px 24px; max-width: 1100px; margin: 0 auto; }
    .empty { text-align: center; padding: 80px 0; color: var(--dim); font-size: 14px; }

    /* ── note row ── */
    .note-row { display: flex; gap: 14px; padding: 12px 0;
                border-bottom: 1px solid var(--border); cursor: pointer;
                transition: background .12s; border-radius: 6px; }
    .note-row:hover { background: var(--surface); padding-left: 8px; padding-right: 8px; }
    .note-thumb { width: 80px; height: 80px; object-fit: cover; border-radius: 6px;
                  background: var(--surface2); flex-shrink: 0; }
    .note-thumb-placeholder { width: 80px; height: 80px; border-radius: 6px;
                               background: var(--surface2); flex-shrink: 0; }
    .note-info { flex: 1; min-width: 0; display: flex; flex-direction: column; justify-content: center; gap: 5px; }
    .note-title { font-size: 14px; font-weight: 500; line-height: 1.4;
                  display: -webkit-box; -webkit-line-clamp: 2;
                  -webkit-box-orient: vertical; overflow: hidden; }
    .note-meta { font-size: 12px; color: var(--dim); }
    .note-tags { display: flex; gap: 6px; flex-wrap: wrap; }
    .note-tag { font-size: 11px; color: var(--accent); background: var(--accent-dim);
                padding: 1px 6px; border-radius: 10px; }
    .note-time { font-size: 11px; color: var(--dim); }

    /* ── profile row ── */
    .profile-row { display: flex; gap: 14px; padding: 12px 0;
                   border-bottom: 1px solid var(--border); cursor: pointer;
                   align-items: center; border-radius: 6px; transition: background .12s; }
    .profile-row:hover { background: var(--surface); padding-left: 8px; padding-right: 8px; }
    .profile-avatar { width: 52px; height: 52px; border-radius: 50%; object-fit: cover;
                      background: var(--surface2); flex-shrink: 0; }
    .profile-info { flex: 1; }
    .profile-name { font-size: 14px; font-weight: 500; }
    .profile-meta { font-size: 12px; color: var(--dim); margin-top: 3px; }

    /* ── load more ── */
    #load-more-btn { display: block; margin: 20px auto; padding: 8px 24px;
                     border-radius: 6px; font-size: 13px; cursor: pointer;
                     border: 1px solid var(--border); background: var(--surface);
                     color: var(--dim); }
    #load-more-btn:hover { border-color: var(--accent); color: var(--accent); }

    /* ── modal overlay ── */
    #modal-overlay { display: none; position: fixed; inset: 0;
                     background: rgba(0,0,0,.75); z-index: 200;
                     align-items: center; justify-content: center; padding: 20px; }
    #modal-overlay.open { display: flex; }
    #modal-box { background: var(--surface); border-radius: 12px;
                 width: 100%; max-width: 680px; max-height: 90vh;
                 overflow-y: auto; padding: 24px; position: relative; }

    /* ── modal close ── */
    #modal-close { position: absolute; top: 14px; right: 16px;
                   font-size: 20px; cursor: pointer; color: var(--dim);
                   background: none; border: none; line-height: 1; }
    #modal-close:hover { color: var(--text); }

    /* ── image gallery ── */
    .gallery { position: relative; margin-bottom: 16px; }
    .gallery-track { display: flex; gap: 8px; overflow-x: auto; scroll-snap-type: x mandatory;
                     scrollbar-width: none; -ms-overflow-style: none; }
    .gallery-track::-webkit-scrollbar { display: none; }
    .gallery-img { width: 260px; height: 260px; object-fit: cover; border-radius: 8px;
                   flex-shrink: 0; scroll-snap-align: start; }

    /* ── modal content ── */
    .modal-title { font-size: 18px; font-weight: 600; margin-bottom: 8px; line-height: 1.4; }
    .modal-meta { font-size: 13px; color: var(--dim); margin-bottom: 12px; line-height: 1.8; }
    .modal-tags { display: flex; gap: 6px; flex-wrap: wrap; margin-bottom: 16px; }
    .modal-section { font-size: 12px; font-weight: 600; color: var(--dim);
                     text-transform: uppercase; letter-spacing: .08em;
                     border-bottom: 1px solid var(--border); padding-bottom: 6px; margin-bottom: 12px; }
    .modal-content { font-size: 14px; line-height: 1.8; white-space: pre-wrap;
                     color: var(--text); margin-bottom: 24px; }
    .comment-item { padding: 10px 0; border-bottom: 1px solid var(--border); }
    .comment-author { font-size: 12px; font-weight: 600; color: var(--accent); margin-bottom: 4px; }
    .comment-text { font-size: 13px; line-height: 1.6; }
    .comment-likes { font-size: 11px; color: var(--dim); margin-top: 3px; }

    /* ── profile modal ── */
    .profile-modal-header { display: flex; gap: 16px; align-items: center; margin-bottom: 20px; }
    .profile-modal-avatar { width: 64px; height: 64px; border-radius: 50%;
                            object-fit: cover; background: var(--surface2); }
    .profile-modal-name { font-size: 18px; font-weight: 600; }
    .profile-modal-stats { font-size: 13px; color: var(--dim); margin-top: 4px; }
    .profile-modal-bio { font-size: 13px; color: var(--dim); margin-bottom: 20px; }
    .profile-posts-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(140px, 1fr)); gap: 10px; }
    .profile-post-card { background: var(--surface2); border-radius: 8px; overflow: hidden; }
    .profile-post-cover { width: 100%; aspect-ratio: 1; object-fit: cover; background: var(--bg); display: block; }
    .profile-post-info { padding: 6px 8px; font-size: 11px; color: var(--dim); }
    .profile-post-title { font-size: 12px; color: var(--text); margin-bottom: 2px;
                          display: -webkit-box; -webkit-line-clamp: 2;
                          -webkit-box-orient: vertical; overflow: hidden; }
  </style>
</head>
<body>

<header>
  <h1>📖 浏览历史</h1>
  <input id="search-input" type="text" placeholder="搜索标题、内容、作者…">
  <input id="date-input" type="date">
  <div class="tabs">
    <button class="tab active" data-tab="notes">帖子</button>
    <button class="tab" data-tab="profiles">主页</button>
  </div>
  <span id="total-badge">共 0 条</span>
</header>

<main id="main-content">
  <div class="empty">加载中…</div>
</main>

<!-- Modal -->
<div id="modal-overlay">
  <div id="modal-box">
    <button id="modal-close">✕</button>
    <div id="modal-inner"></div>
  </div>
</div>

<script>
const API = '/api';
let activeTab = 'notes';
let currentOffset = 0;
const LIMIT = 50;
let searchTimer = null;
let allLoaded = false;

// ── init ──────────────────────────────────────────────────────────────────────

function init() {
  loadNotes();
  document.getElementById('search-input').addEventListener('input', () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => { currentOffset = 0; allLoaded = false; loadNotes(); }, 300);
  });
  document.getElementById('date-input').addEventListener('change', () => {
    currentOffset = 0; allLoaded = false; loadNotes();
  });
  document.querySelectorAll('.tab').forEach(btn => {
    btn.addEventListener('click', () => {
      document.querySelectorAll('.tab').forEach(t => t.classList.remove('active'));
      btn.classList.add('active');
      activeTab = btn.dataset.tab;
      currentOffset = 0; allLoaded = false;
      activeTab === 'notes' ? loadNotes() : loadProfiles();
    });
  });
  document.getElementById('modal-overlay').addEventListener('click', e => {
    if (e.target === document.getElementById('modal-overlay')) closeModal();
  });
  document.getElementById('modal-close').addEventListener('click', closeModal);
  document.addEventListener('keydown', e => { if (e.key === 'Escape') closeModal(); });
}

// ── notes ─────────────────────────────────────────────────────────────────────

async function loadNotes(append = false) {
  const q    = document.getElementById('search-input').value.trim();
  const date = document.getElementById('date-input').value;
  const params = new URLSearchParams({ q, date, limit: LIMIT, offset: currentOffset });
  try {
    const notes = await apiFetch(`/history/notes?${params}`);
    if (!append) {
      renderNoteList(notes);
    } else {
      appendNoteRows(notes);
    }
    allLoaded = notes.length < LIMIT;
    document.getElementById('total-badge').textContent = `共 ${
      document.querySelectorAll('.note-row').length
    } 条`;
    renderLoadMore();
  } catch (_) {
    document.getElementById('main-content').innerHTML =
      '<div class="empty">无法连接本地服务</div>';
  }
}

function renderNoteList(notes) {
  const main = document.getElementById('main-content');
  if (notes.length === 0) { main.innerHTML = '<div class="empty">暂无记录</div>'; return; }
  main.innerHTML = notes.map(noteRowHTML).join('');
  attachNoteEvents();
}

function appendNoteRows(notes) {
  if (notes.length === 0) return;
  const main = document.getElementById('main-content');
  const btn = document.getElementById('load-more-btn');
  if (btn) btn.remove();
  main.insertAdjacentHTML('beforeend', notes.map(noteRowHTML).join(''));
  attachNoteEvents();
}

function renderLoadMore() {
  const existing = document.getElementById('load-more-btn');
  if (existing) existing.remove();
  if (!allLoaded && document.querySelectorAll('.note-row').length > 0) {
    const btn = document.createElement('button');
    btn.id = 'load-more-btn';
    btn.textContent = '加载更多';
    btn.addEventListener('click', () => {
      currentOffset += LIMIT;
      loadNotes(true);
    });
    document.getElementById('main-content').appendChild(btn);
  }
}

function noteRowHTML(n) {
  const img = (n.images || [])[0] || '';
  const thumb = img
    ? `<img class="note-thumb" src="${esc(img)}" loading="lazy" onerror="this.className='note-thumb-placeholder'">`
    : `<div class="note-thumb-placeholder"></div>`;
  const tags = (n.tags || []).slice(0, 3).map(t =>
    `<span class="note-tag">${esc(t)}</span>`
  ).join('');
  const time = (n.captured_at || '').slice(0, 16).replace('T', ' ');
  return `
    <div class="note-row" data-id="${esc(n.note_id)}">
      ${thumb}
      <div class="note-info">
        <div class="note-title">${esc(n.title || '（无标题）')}</div>
        <div class="note-meta">
          👤 ${esc(n.author_name || '—')} · ❤️ ${fmt(n.likes)} · ⭐ ${fmt(n.collects)} · 💬 ${fmt(n.comments_count)}
        </div>
        <div class="note-tags">${tags}</div>
        <div class="note-time">${time}</div>
      </div>
    </div>`;
}

function attachNoteEvents() {
  document.querySelectorAll('.note-row').forEach(row => {
    row.addEventListener('click', () => openNoteModal(row.dataset.id));
  });
}

// ── profiles ──────────────────────────────────────────────────────────────────

async function loadProfiles() {
  try {
    const profiles = await apiFetch('/history/profiles');
    const main = document.getElementById('main-content');
    if (profiles.length === 0) { main.innerHTML = '<div class="empty">暂无主页记录</div>'; return; }
    main.innerHTML = profiles.map(profileRowHTML).join('');
    document.getElementById('total-badge').textContent = `共 ${profiles.length} 条`;
    document.querySelectorAll('.profile-row').forEach(row => {
      row.addEventListener('click', () => openProfileModal(row.dataset.id));
    });
  } catch (_) {
    document.getElementById('main-content').innerHTML =
      '<div class="empty">无法连接本地服务</div>';
  }
}

function profileRowHTML(p) {
  const avatar = p.avatar_url
    ? `<img class="profile-avatar" src="${esc(p.avatar_url)}" onerror="this.style.display='none'">`
    : `<div class="profile-avatar"></div>`;
  const time = (p.captured_at || '').slice(0, 10);
  return `
    <div class="profile-row" data-id="${esc(p.user_id)}">
      ${avatar}
      <div class="profile-info">
        <div class="profile-name">${esc(p.nickname || p.user_id)}</div>
        <div class="profile-meta">
          粉丝 ${fmt(p.fans)} · 关注 ${fmt(p.following)} · ${(p.posts || []).length} 篇帖子 · ${time}
        </div>
      </div>
    </div>`;
}

// ── modals ────────────────────────────────────────────────────────────────────

async function openNoteModal(note_id) {
  try {
    const data = await apiFetch(`/history/note/${encodeURIComponent(note_id)}`);
    const note = data.note || {};
    const comments = data.comments || [];
    const images = note.images || [];

    const gallery = images.length > 0
      ? `<div class="gallery"><div class="gallery-track">
          ${images.map(u => `<img class="gallery-img" src="${esc(u)}" loading="lazy">`).join('')}
         </div></div>`
      : '';

    const tags = (note.tags || []).map(t =>
      `<span class="note-tag">${esc(t)}</span>`
    ).join('');

    const commentsHtml = comments.length > 0
      ? `<div class="modal-section">💬 评论（${comments.length} 条）</div>` +
        comments.map(c => `
          <div class="comment-item">
            <div class="comment-author">${esc(c.author_name || '匿名')}</div>
            <div class="comment-text">${esc(c.content)}</div>
            <div class="comment-likes">❤️ ${fmt(c.likes)}</div>
          </div>`).join('')
      : '';

    document.getElementById('modal-inner').innerHTML = `
      ${gallery}
      <div class="modal-title">${esc(note.title || '（无标题）')}</div>
      <div class="modal-meta">
        👤 ${esc(note.author_name || '—')} · ❤️ ${fmt(note.likes)} · ⭐ ${fmt(note.collects)} · 💬 ${fmt(note.comments_count)}
      </div>
      <div class="modal-tags">${tags}</div>
      ${note.full_content
        ? `<div class="modal-section">正文</div>
           <div class="modal-content">${esc(note.full_content)}</div>`
        : ''}
      ${commentsHtml}
    `;
    openModal();
  } catch (_) {}
}

async function openProfileModal(user_id) {
  try {
    const p = await apiFetch(`/history/profile/${encodeURIComponent(user_id)}`);
    const posts = p.posts || [];
    const postsHtml = posts.length > 0
      ? `<div class="modal-section">帖子（${posts.length} 篇）</div>
         <div class="profile-posts-grid">
           ${posts.map(post => `
             <div class="profile-post-card">
               ${post.cover_url
                 ? `<img class="profile-post-cover" src="${esc(post.cover_url)}" loading="lazy">`
                 : `<div class="profile-post-cover"></div>`}
               <div class="profile-post-info">
                 <div class="profile-post-title">${esc(post.title || '无标题')}</div>
                 ❤️ ${fmt(post.likes)}
               </div>
             </div>`).join('')}
         </div>`
      : '<div class="empty" style="padding:20px 0">暂无帖子记录</div>';

    document.getElementById('modal-inner').innerHTML = `
      <div class="profile-modal-header">
        ${p.avatar_url
          ? `<img class="profile-modal-avatar" src="${esc(p.avatar_url)}">`
          : `<div class="profile-modal-avatar"></div>`}
        <div>
          <div class="profile-modal-name">${esc(p.nickname || p.user_id)}</div>
          <div class="profile-modal-stats">粉丝 ${fmt(p.fans)} · 关注 ${fmt(p.following)}</div>
        </div>
      </div>
      ${p.bio ? `<div class="profile-modal-bio">${esc(p.bio)}</div>` : ''}
      ${postsHtml}
    `;
    openModal();
  } catch (_) {}
}

function openModal()  { document.getElementById('modal-overlay').classList.add('open'); }
function closeModal() { document.getElementById('modal-overlay').classList.remove('open'); }

// ── helpers ───────────────────────────────────────────────────────────────────

async function apiFetch(path) {
  const resp = await fetch(API + path);
  if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
  return resp.json();
}

function fmt(n) {
  if (n == null || n === 0) return '0';
  if (n >= 10000) return (n / 10000).toFixed(1) + '万';
  return String(n);
}

function esc(s) {
  return String(s || '')
    .replace(/&/g, '&amp;').replace(/</g, '&lt;')
    .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}

init();
</script>
</body>
</html>
```

- [ ] **Step 2: 全量测试**

```bash
.venv/bin/pytest tests/ -v 2>&1 | tail -5
```

预期：全部 passed

- [ ] **Step 3: Commit**

```bash
git add web/static/history.html
git commit -m "feat: history.html — note list + profile list + modal detail"
```

---

### Task 7: 端到端手动验收

- [ ] **Step 1: 启动服务**

```bash
.venv/bin/python cli.py serve start
```

确认输出包含 `Web 服务已启动`。

- [ ] **Step 2: 重新加载扩展**

打开 `chrome://extensions/`，点击 Web Capture 的刷新按钮。

- [ ] **Step 3: 访问小红书，触发各类采集**

1. 打开 `https://www.xiaohongshu.com`，滚动首页
2. 搜索任意关键词，点击打开一篇帖子
3. 在帖子内向下滚动评论区
4. 点击作者名进入作者主页，向下滚动帖子列表

- [ ] **Step 4: 验证 DB 有数据**

```bash
.venv/bin/python -c "
import storage; storage.DB_PATH = __import__('pathlib').Path.home() / '.xhs' / 'history.db'
notes = storage.search_note_details('', '', 5, 0)
print('notes:', len(notes))
profiles = storage.list_profiles()
print('profiles:', len(profiles))
"
```

预期：notes > 0，profiles >= 0（主页需要访问过某人主页）

- [ ] **Step 5: 打开 history 页面验证 UI**

浏览器访问 `http://localhost:8765/history`：
- 帖子 tab 显示宽行列表（左缩略图，右标题/作者/数据）
- 搜索框输入关键词，列表实时过滤
- 选择日期，过滤当天数据
- 点击一行，Modal 弹出显示图片、全文、评论
- 切换到主页 tab，显示已访问的作者列表
- 点击作者，Modal 显示作者信息和帖子

- [ ] **Step 6: 全量测试**

```bash
.venv/bin/pytest tests/ -v 2>&1 | tail -5
```

预期：全部 passed
