# XHS 深度抓取 + 本地 Web 服务 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在现有 XHR 拦截搜索的基础上，新增 `--deep` 真人点击深度抓取（帖子正文+评论+作者主页），扩展 SQLite schema，并提供 `serve start/stop` 本地 FastAPI Web 服务查看历史数据。

**Architecture:** 搜索走现有 XHR 拦截（不动）；`--deep` 新开 headless=False 可见浏览器，逐帖导航点击，随机长延迟规避风控，结果写三张新表（notes/authors/comments）；Web 服务读 `searches`（现有）+ 新表，以 uvicorn 子进程后台运行，PID 文件管理生命周期。

**Tech Stack:** Python 3.14, Playwright, FastAPI, uvicorn, SQLite（`~/.xhs/history.db`），原生 HTML/CSS/JS

## Global Constraints

- Python 虚拟环境：`.venv/bin/python`，不使用系统 Python
- 数据库文件：`~/.xhs/history.db`（与现有 `searches` 表共存，不破坏现有数据）
- 浏览器 profile：`~/.xhs/profile`（复用现有登录态）
- Web 服务默认端口：`8765`，PID 文件：`~/.xhs/server.pid`
- 所有新文件严格遵循现有代码风格（简洁注释，无 type: ignore，f-string）
- `requirements.txt` 只加 `fastapi>=0.111.0` 和 `uvicorn[standard]>=0.29.0`

---

## 文件变更清单

| 文件 | 操作 | 职责 |
|---|---|---|
| `storage.py` | 修改 | 新增 notes/authors/comments 表 DDL + CRUD |
| `scraper.py` | 修改 | 新增 `deep_fetch_notes()` + 私有 helper 函数 |
| `cli.py` | 修改 | search 加 `--deep`/`--force-refetch`；新增 `serve` 命令 |
| `requirements.txt` | 修改 | 新增 fastapi + uvicorn |
| `web/__init__.py` | 新增 | 空文件，使 web/ 成为 package |
| `web/server.py` | 新增 | FastAPI app，路由注册，静态文件 |
| `web/api.py` | 新增 | 3 个 JSON 接口 |
| `web/static/index.html` | 新增 | 单文件前端（HTML + CSS + JS） |
| `tests/test_storage_deep.py` | 新增 | storage 新函数的单元测试 |
| `tests/test_web_api.py` | 新增 | FastAPI 接口测试 |

---

### Task 1: 扩展 storage.py — 新表 DDL + CRUD

**Files:**
- Modify: `storage.py`
- Create: `tests/test_storage_deep.py`

**Interfaces:**
- Produces:
  - `_init_deep_tables() -> None`
  - `upsert_note(note: dict) -> None`  — note 字段见下方
  - `save_author(author: dict) -> None` — author 字段见下方
  - `save_comments(note_id: str, comments: list[dict]) -> None`
  - `get_note_deep_status(note_id: str) -> bool`
  - `get_keywords_stats() -> list[dict]`  — `[{keyword, note_count, last_searched_at}]`
  - `get_notes_for_web(keyword: str) -> list[dict]`
  - `get_note_detail(note_id: str) -> dict`  — `{note, author, comments}`

**note dict 字段（upsert_note 接受）：**
`note_id, keyword, title, content, image_urls(list), cover_url, likes, collects, comments_count, published_at, author_user_id, author_nickname, author_avatar, url, deep_fetched_at`

**author dict 字段（save_author 接受）：**
`user_id, nickname, avatar_url, bio, fans, following, likes_received, recent_notes(list[dict]), fetched_at`

**comment dict 字段（save_comments 接受）：**
`author_name, author_avatar, content, likes, created_at`

- [ ] **Step 1: 写失败测试**

创建 `tests/__init__.py`（空文件）和 `tests/test_storage_deep.py`：

```python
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
```

- [ ] **Step 2: 运行测试，确认失败**

```bash
cd /Users/tongqianwen/ExpProjects/learn/web-fetch
.venv/bin/python -m pytest tests/test_storage_deep.py -v 2>&1 | head -40
```

预期：`AttributeError` 或 `ImportError`（函数未实现）

- [ ] **Step 3: 在 storage.py 末尾追加新函数**

在 `storage.py` 末尾（`load()` 函数之后）追加：

```python


# ── deep-fetch tables ─────────────────────────────────────────────────────────

def _init_deep_tables() -> None:
    """Create notes, authors, comments tables if they don't exist."""
    with _connect() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS notes (
                note_id          TEXT PRIMARY KEY,
                keyword          TEXT NOT NULL DEFAULT '',
                title            TEXT NOT NULL DEFAULT '',
                content          TEXT NOT NULL DEFAULT '',
                image_urls       TEXT NOT NULL DEFAULT '[]',
                cover_url        TEXT NOT NULL DEFAULT '',
                likes            INTEGER NOT NULL DEFAULT 0,
                collects         INTEGER NOT NULL DEFAULT 0,
                comments_count   INTEGER NOT NULL DEFAULT 0,
                published_at     TEXT NOT NULL DEFAULT '',
                author_user_id   TEXT NOT NULL DEFAULT '',
                author_nickname  TEXT NOT NULL DEFAULT '',
                author_avatar    TEXT NOT NULL DEFAULT '',
                url              TEXT NOT NULL DEFAULT '',
                deep_fetched_at  TEXT
            );

            CREATE TABLE IF NOT EXISTS authors (
                user_id          TEXT PRIMARY KEY,
                nickname         TEXT NOT NULL DEFAULT '',
                avatar_url       TEXT NOT NULL DEFAULT '',
                bio              TEXT NOT NULL DEFAULT '',
                fans             INTEGER NOT NULL DEFAULT -1,
                following        INTEGER NOT NULL DEFAULT 0,
                likes_received   INTEGER NOT NULL DEFAULT 0,
                recent_notes     TEXT NOT NULL DEFAULT '[]',
                fetched_at       TEXT
            );

            CREATE TABLE IF NOT EXISTS comments (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                note_id      TEXT NOT NULL,
                author_name  TEXT NOT NULL DEFAULT '',
                author_avatar TEXT NOT NULL DEFAULT '',
                content      TEXT NOT NULL DEFAULT '',
                likes        INTEGER NOT NULL DEFAULT 0,
                created_at   TEXT NOT NULL DEFAULT ''
            );
            """
        )


def upsert_note(note: dict) -> None:
    """Insert or update a note. If updating, merges keywords."""
    _init_deep_tables()
    note_id = note["note_id"]
    with _connect() as conn:
        existing = conn.execute(
            "SELECT keyword FROM notes WHERE note_id = ?", (note_id,)
        ).fetchone()

        if existing:
            # Merge keyword list
            existing_kws = set(k for k in (existing["keyword"] or "").split(",") if k)
            new_kw = note.get("keyword", "")
            if new_kw:
                existing_kws.add(new_kw)
            merged = ",".join(sorted(existing_kws))

            # Only update deep fields when deep_fetched_at is provided
            if note.get("deep_fetched_at"):
                conn.execute(
                    """
                    UPDATE notes SET
                        keyword = ?, title = ?, content = ?, image_urls = ?,
                        cover_url = ?, likes = ?, collects = ?, comments_count = ?,
                        published_at = ?, author_user_id = ?, author_nickname = ?,
                        author_avatar = ?, url = ?, deep_fetched_at = ?
                    WHERE note_id = ?
                    """,
                    (
                        merged,
                        note.get("title", ""),
                        note.get("content", ""),
                        json.dumps(note.get("image_urls", []), ensure_ascii=False),
                        note.get("cover_url", ""),
                        note.get("likes", 0),
                        note.get("collects", 0),
                        note.get("comments_count", 0),
                        note.get("published_at", ""),
                        note.get("author_user_id", ""),
                        note.get("author_nickname", ""),
                        note.get("author_avatar", ""),
                        note.get("url", ""),
                        note.get("deep_fetched_at"),
                        note_id,
                    ),
                )
            else:
                conn.execute(
                    "UPDATE notes SET keyword = ? WHERE note_id = ?",
                    (merged, note_id),
                )
        else:
            conn.execute(
                """
                INSERT INTO notes (
                    note_id, keyword, title, content, image_urls, cover_url,
                    likes, collects, comments_count, published_at,
                    author_user_id, author_nickname, author_avatar,
                    url, deep_fetched_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    note_id,
                    note.get("keyword", ""),
                    note.get("title", ""),
                    note.get("content", "") or "",
                    json.dumps(note.get("image_urls", []), ensure_ascii=False),
                    note.get("cover_url", ""),
                    note.get("likes", 0),
                    note.get("collects", 0),
                    note.get("comments_count", 0),
                    note.get("published_at", ""),
                    note.get("author_user_id", ""),
                    note.get("author_nickname", ""),
                    note.get("author_avatar", ""),
                    note.get("url", ""),
                    note.get("deep_fetched_at"),
                ),
            )


def save_author(author: dict) -> None:
    """Insert or replace an author record."""
    _init_deep_tables()
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO authors (
                user_id, nickname, avatar_url, bio, fans, following,
                likes_received, recent_notes, fetched_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                nickname = excluded.nickname,
                avatar_url = excluded.avatar_url,
                bio = excluded.bio,
                fans = excluded.fans,
                following = excluded.following,
                likes_received = excluded.likes_received,
                recent_notes = excluded.recent_notes,
                fetched_at = excluded.fetched_at
            """,
            (
                author["user_id"],
                author.get("nickname", ""),
                author.get("avatar_url", ""),
                author.get("bio", ""),
                author.get("fans", -1),
                author.get("following", 0),
                author.get("likes_received", 0),
                json.dumps(author.get("recent_notes", []), ensure_ascii=False),
                author.get("fetched_at", datetime.now().isoformat(timespec="seconds")),
            ),
        )


def save_comments(note_id: str, comments: list[dict]) -> None:
    """Replace all comments for a note (delete-then-insert)."""
    _init_deep_tables()
    with _connect() as conn:
        conn.execute("DELETE FROM comments WHERE note_id = ?", (note_id,))
        conn.executemany(
            """
            INSERT INTO comments (note_id, author_name, author_avatar, content, likes, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    note_id,
                    c.get("author_name", ""),
                    c.get("author_avatar", ""),
                    c.get("content", ""),
                    c.get("likes", 0),
                    c.get("created_at", ""),
                )
                for c in comments
            ],
        )


def get_note_deep_status(note_id: str) -> bool:
    """Return True if the note has been deep-fetched."""
    _init_deep_tables()
    with _connect() as conn:
        row = conn.execute(
            "SELECT deep_fetched_at FROM notes WHERE note_id = ? AND deep_fetched_at IS NOT NULL",
            (note_id,),
        ).fetchone()
    return row is not None


def get_keywords_stats() -> list[dict]:
    """Return keyword stats (most recent search per keyword) for web API."""
    _init()
    with _connect() as conn:
        rows = conn.execute(
            """
            SELECT s.keyword,
                   json_array_length(s.results) AS note_count,
                   s.fetched_at                 AS last_searched_at
            FROM searches s
            WHERE s.id = (
                SELECT id FROM searches s2
                WHERE s2.keyword = s.keyword
                ORDER BY id DESC LIMIT 1
            )
            ORDER BY s.fetched_at DESC
            """
        ).fetchall()
    return [dict(r) for r in rows]


def get_notes_for_web(keyword: str) -> list[dict]:
    """
    Return notes list for a keyword (from most recent search run),
    augmented with deep_fetched_at from notes table.
    """
    _init()
    _init_deep_tables()
    with _connect() as conn:
        row = conn.execute(
            "SELECT results FROM searches WHERE keyword = ? ORDER BY id DESC LIMIT 1",
            (keyword,),
        ).fetchone()
    if not row:
        return []

    raw_notes: list[dict] = json.loads(row["results"])
    note_ids = [n.get("id") or n.get("note_id", "") for n in raw_notes]

    if note_ids:
        with _connect() as conn:
            placeholders = ",".join("?" * len(note_ids))
            deep_rows = conn.execute(
                f"SELECT note_id, deep_fetched_at FROM notes WHERE note_id IN ({placeholders})",
                note_ids,
            ).fetchall()
        deep_map = {r["note_id"]: r["deep_fetched_at"] for r in deep_rows}
    else:
        deep_map = {}

    result = []
    for n in raw_notes:
        note_id = n.get("id") or n.get("note_id", "")
        result.append(
            {
                "note_id": note_id,
                "title": n.get("title", ""),
                "cover_url": n.get("cover_url", ""),
                "likes": n.get("likes", 0),
                "collects": n.get("collects", 0),
                "comments_count": n.get("comments", 0),
                "published_at": n.get("published_at", ""),
                "author_nickname": n.get("author", ""),
                "author_user_id": n.get("author_user_id", ""),
                "url": n.get("url", ""),
                "deep_fetched_at": deep_map.get(note_id),
            }
        )
    return result


def get_note_detail(note_id: str) -> dict:
    """Return full note detail: {note, author, comments}. Empty dict if not found."""
    _init_deep_tables()
    with _connect() as conn:
        note_row = conn.execute(
            "SELECT * FROM notes WHERE note_id = ?", (note_id,)
        ).fetchone()
        if not note_row:
            return {}

        note = dict(note_row)

        author_row = (
            conn.execute(
                "SELECT * FROM authors WHERE user_id = ?",
                (note["author_user_id"],),
            ).fetchone()
            if note.get("author_user_id")
            else None
        )

        comment_rows = conn.execute(
            "SELECT * FROM comments WHERE note_id = ? ORDER BY id",
            (note_id,),
        ).fetchall()

    author = dict(author_row) if author_row else None
    if author and author.get("recent_notes"):
        author["recent_notes_parsed"] = json.loads(author["recent_notes"])

    return {
        "note": note,
        "author": author,
        "comments": [dict(r) for r in comment_rows],
    }
```

- [ ] **Step 4: 运行测试，确认通过**

```bash
cd /Users/tongqianwen/ExpProjects/learn/web-fetch
.venv/bin/python -m pytest tests/test_storage_deep.py -v
```

预期输出（全部 PASSED）：
```
tests/test_storage_deep.py::test_upsert_note_insert PASSED
tests/test_storage_deep.py::test_upsert_note_no_deep_fetch PASSED
tests/test_storage_deep.py::test_upsert_note_keyword_merge PASSED
tests/test_storage_deep.py::test_save_author PASSED
tests/test_storage_deep.py::test_save_comments PASSED
tests/test_storage_deep.py::test_save_comments_replaces_existing PASSED
tests/test_storage_deep.py::test_get_note_detail_missing PASSED
tests/test_storage_deep.py::test_get_keywords_stats PASSED
tests/test_storage_deep.py::test_get_notes_for_web PASSED
```

- [ ] **Step 5: Commit**

```bash
git add storage.py tests/__init__.py tests/test_storage_deep.py
git commit -m "feat(storage): add notes/authors/comments tables and CRUD

Co-Authored-By: Claude Opus 4.8 (1M context) <noreply@anthropic.com>"
```

---

### Task 2: 深度抓取 scraper 函数

**Files:**
- Modify: `scraper.py`

**Interfaces:**
- Consumes: `storage.get_note_deep_status(note_id)`, `storage.upsert_note()`, `storage.save_author()`, `storage.save_comments()`
- Produces: `deep_fetch_notes(notes: list[dict], force_refetch: bool = False) -> None`

> 浏览器自动化不做单元测试；本 task 以人工验证为收尾。

- [ ] **Step 1: 在 scraper.py 末尾追加深度抓取函数**

在 `scraper.py` 末尾（`search()` 函数之后）追加：

```python


# ── deep fetch ────────────────────────────────────────────────────────────────

async def _extract_note_content(page: Page) -> str:
    """Extract full text body from a note detail page."""
    # Try to click "全文" expand button
    try:
        for sel in (".expand", "#detail-desc .expand", "[class*='expand']"):
            btn = await page.query_selector(sel)
            if btn:
                await btn.click()
                await asyncio.sleep(0.8)
                break
    except Exception:
        pass

    for sel in ("#detail-desc", ".note-content .desc", ".desc", ".content .desc"):
        el = await page.query_selector(sel)
        if el:
            text = (await el.inner_text()).strip()
            if text:
                return text
    return ""


async def _extract_note_images(page: Page) -> list[str]:
    """Extract all image URLs from note page (filters avatars/icons)."""
    return await page.evaluate(
        """() => {
            const seen = new Set();
            const result = [];
            const imgs = document.querySelectorAll(
                '.swiper-slide img, .carousel img, .note-slider img, .media-container img'
            );
            imgs.forEach(img => {
                const src = img.src || img.dataset.src || '';
                if (src && !seen.has(src)
                    && !src.includes('avatar')
                    && !src.includes('icon')
                    && (src.startsWith('http'))) {
                    seen.add(src);
                    result.push(src);
                }
            });
            return result;
        }"""
    )


async def _extract_comments(page: Page, max_comments: int = 15) -> list[dict]:
    """Scroll into comments section and extract top comments."""
    await page.evaluate("window.scrollBy(0, window.innerHeight * 2)")
    await asyncio.sleep(1.5)

    return await page.evaluate(
        f"""() => {{
            const results = [];
            const items = document.querySelectorAll(
                '.comment-item, [class*="commentItem"], [class*="comment-item"]'
            );
            for (let i = 0; i < Math.min(items.length, {max_comments}); i++) {{
                const item = items[i];
                const authorEl = item.querySelector(
                    '.author-name, .nickname, [class*="nickname"], [class*="authorName"]'
                );
                const contentEl = item.querySelector(
                    '.content, .comment-content, [class*="content"]'
                );
                const likesEl = item.querySelector(
                    '.count, .like-count, [class*="count"]'
                );
                const timeEl = item.querySelector(
                    '.date, .time, [class*="date"], [class*="time"]'
                );
                const content = contentEl ? contentEl.innerText.trim() : '';
                if (content) {{
                    results.push({{
                        author_name:  authorEl  ? authorEl.innerText.trim()  : '',
                        author_avatar: '',
                        content:      content,
                        likes:        parseInt(
                            (likesEl ? likesEl.innerText.trim() : '0')
                                .replace(/[^0-9]/g, '') || '0'
                        ) || 0,
                        created_at:   timeEl ? timeEl.innerText.trim() : '',
                    }});
                }}
            }}
            return results;
        }}"""
    )


async def _navigate_to_author(page: Page) -> bool:
    """Click the author avatar/name to navigate to their profile page."""
    for sel in (
        ".author-wrapper .name",
        ".note-user .nickname",
        ".user-info .name",
        "[class*='author'] [class*='nickname']",
        "[class*='author'] [class*='name']",
    ):
        try:
            el = await page.query_selector(sel)
            if el:
                await el.click()
                await page.wait_for_load_state("networkidle", timeout=15_000)
                return True
        except Exception:
            continue
    return False


async def _extract_author_info(page: Page) -> dict:
    """Extract author profile data from their profile page."""
    await asyncio.sleep(1.5)

    raw = await page.evaluate(
        """() => {
            function findCountNear(label) {
                for (const el of document.querySelectorAll('*')) {
                    if (el.children.length === 0
                            && (el.innerText || '').trim() === label) {
                        const prev = el.previousElementSibling;
                        if (prev) return prev.innerText.trim();
                        const par = el.parentElement;
                        if (par && par.previousElementSibling)
                            return par.previousElementSibling.innerText.trim();
                    }
                }
                return '0';
            }
            const nameEl    = document.querySelector(
                '.user-nickname, .nickname, [class*="nickname"]'
            );
            const bioEl     = document.querySelector(
                '.user-desc, .bio, [class*="desc"]'
            );
            const avatarEl  = document.querySelector(
                '.avatar img, .user-avatar img, [class*="avatar"] img'
            );
            const noteItems = document.querySelectorAll(
                '.note-item, [class*="noteItem"], [class*="note-item"]'
            );
            const recentNotes = [];
            for (let i = 0; i < Math.min(noteItems.length, 12); i++) {
                const item     = noteItems[i];
                const titleEl  = item.querySelector('.title, [class*="title"]');
                const coverEl  = item.querySelector('img');
                const likeEl   = item.querySelector('.count, [class*="count"]');
                recentNotes.push({
                    title:     titleEl ? titleEl.innerText.trim() : '',
                    cover_url: coverEl ? (coverEl.src || coverEl.dataset.src || '') : '',
                    likes:     parseInt(
                        (likeEl ? likeEl.innerText.trim() : '0')
                            .replace(/[^0-9]/g, '') || '0'
                    ) || 0,
                });
            }
            return {
                nickname:       nameEl   ? nameEl.innerText.trim()   : '',
                bio:            bioEl    ? bioEl.innerText.trim()     : '',
                avatar_url:     avatarEl ? avatarEl.src               : '',
                fans_raw:       findCountNear('粉丝'),
                following_raw:  findCountNear('关注'),
                likes_raw:      findCountNear('获赞与收藏'),
                recent_notes:   recentNotes,
                profile_url:    window.location.href,
            };
        }"""
    )

    url = raw.get("profile_url", "")
    uid_match = re.search(r"/user/profile/([a-f0-9]+)", url)
    user_id = uid_match.group(1) if uid_match else ""

    return {
        "user_id": user_id,
        "nickname": raw.get("nickname", ""),
        "bio": raw.get("bio", ""),
        "avatar_url": raw.get("avatar_url", ""),
        "fans": _parse_count(raw.get("fans_raw", "0")),
        "following": _parse_count(raw.get("following_raw", "0")),
        "likes_received": _parse_count(raw.get("likes_raw", "0")),
        "recent_notes": raw.get("recent_notes", []),
        "fetched_at": datetime.now().isoformat(timespec="seconds"),
    }


async def _deep_fetch_one(page: Page, note: dict) -> dict | None:
    """
    Navigate to a single note, extract content/comments/author.
    Returns dict with keys: note, author, comments.  None on hard failure.
    """
    try:
        await page.goto(note["url"], wait_until="networkidle", timeout=30_000)
    except Exception:
        # Fallback: try domcontentloaded
        try:
            await page.goto(note["url"], wait_until="domcontentloaded", timeout=30_000)
        except Exception:
            return None

    # Detect redirect to login/error page
    current_url = page.url
    if "login" in current_url or "error" in current_url:
        return None

    await _jitter(1.5, 3.0)

    content    = await _extract_note_content(page)
    image_urls = await _extract_note_images(page)
    comments   = await _extract_comments(page)

    note_id = note.get("id") or note.get("note_id", "")
    enriched_note = {
        "note_id":         note_id,
        "keyword":         note.get("_keyword", ""),
        "title":           note.get("title", ""),
        "content":         content,
        "image_urls":      image_urls or note.get("image_urls", []),
        "cover_url":       note.get("cover_url", ""),
        "likes":           note.get("likes", 0),
        "collects":        note.get("collects", 0),
        "comments_count":  note.get("comments", 0),
        "published_at":    note.get("published_at", ""),
        "author_user_id":  note.get("author_user_id", ""),
        "author_nickname": note.get("author", ""),
        "author_avatar":   note.get("author_avatar", ""),
        "url":             note.get("url", ""),
        "deep_fetched_at": datetime.now().isoformat(timespec="seconds"),
    }

    # Navigate to author page
    author = None
    navigated = await _navigate_to_author(page)
    if navigated:
        await _jitter(2.0, 3.5)
        author = await _extract_author_info(page)
        # Backfill user_id if not detected
        if not author["user_id"] and note.get("author_user_id"):
            author["user_id"] = note["author_user_id"]
        if not author["nickname"] and note.get("author"):
            author["nickname"] = note["author"]

    return {"note": enriched_note, "author": author, "comments": comments}


async def deep_fetch_notes(
    notes: list[dict],
    keyword: str = "",
    force_refetch: bool = False,
) -> None:
    """
    Deep-fetch each note with a visible browser: navigate to each post,
    extract content/comments/author, save to database.
    Notes must be the list returned by search().
    """
    import storage as _storage  # local import to avoid circular dependency

    if not BROWSER_PROFILE.exists():
        raise FileNotFoundError("未找到登录信息，请先运行 `python cli.py login`")

    total = len(notes)
    print(
        f"\n🔍 深度抓取 {total} 篇帖子"
        f"（可见浏览器，预计 {max(1, total * 12 // 60)} 分钟）…\n"
        "   💡 可最小化浏览器窗口，继续使用电脑\n"
    )

    p = await async_playwright().start()
    ctx: BrowserContext = await p.chromium.launch_persistent_context(
        str(BROWSER_PROFILE),
        headless=False,
        user_agent=_UA,
        viewport={"width": 1280, "height": 900},
        args=["--window-position=80,80"],
    )

    try:
        # Warm up
        warmup_page: Page = ctx.pages[0] if ctx.pages else await ctx.new_page()
        await warmup_page.goto(XHS_BASE, wait_until="load", timeout=20_000)
        await _jitter(1.5, 2.5)
        await warmup_page.close()

        for i, note in enumerate(notes, 1):
            note_id = note.get("id") or note.get("note_id", "")
            title_preview = (note.get("title") or "（无标题）")[:30]
            print(f"  [{i}/{total}] {title_preview}…")

            if not force_refetch and _storage.get_note_deep_status(note_id):
                print("    ↳ 已抓取，跳过（--force-refetch 可强制重新抓取）")
                continue

            # Inject keyword for storage
            note["_keyword"] = keyword

            page: Page = await ctx.new_page()
            try:
                result = await _deep_fetch_one(page, note)
                if result:
                    _storage.upsert_note(result["note"])
                    if result.get("author") and result["author"].get("user_id"):
                        _storage.save_author(result["author"])
                    if result.get("comments"):
                        _storage.save_comments(note_id, result["comments"])
                    print(
                        f"    ✅ 正文 {len(result['note'].get('content', ''))} 字 · "
                        f"{len(result.get('comments', []))} 条评论 · "
                        f"粉丝 {result['author'].get('fans', -1) if result.get('author') else '—'}"
                    )
                else:
                    print("    ⚠️  抓取失败（可能触发风控或页面结构变化）")
            except Exception as exc:
                print(f"    ❌ 错误：{exc}")
            finally:
                await page.close()

            if i < total:
                delay = random.uniform(8.0, 15.0)
                print(f"    ⏳ 等待 {delay:.0f} 秒…")
                await asyncio.sleep(delay)

    finally:
        await ctx.close()

    print("\n✅ 深度抓取完成！\n")
```

- [ ] **Step 2: 语法检查**

```bash
cd /Users/tongqianwen/ExpProjects/learn/web-fetch
.venv/bin/python -c "import scraper; print('OK')"
```

预期：`OK`

- [ ] **Step 3: Commit**

```bash
git add scraper.py
git commit -m "feat(scraper): add deep_fetch_notes with visible browser click simulation

Co-Authored-By: Claude Opus 4.8 (1M context) <noreply@anthropic.com>"
```

---

### Task 3: 扩展 CLI — `--deep` flag + `serve` 命令

**Files:**
- Modify: `cli.py`
- Modify: `requirements.txt`

**Interfaces:**
- Consumes: `scraper.deep_fetch_notes(notes, keyword, force_refetch)`, `storage.*`
- Produces:
  - `search` 命令新增 `--deep` / `--force-refetch` 参数
  - `serve start [--port N] [--no-open]` 子命令
  - `serve stop` 子命令

- [ ] **Step 1: 更新 requirements.txt**

将 `requirements.txt` 替换为：

```
playwright>=1.44.0
typer[all]>=0.12.0
rich>=13.7.0
fastapi>=0.111.0
uvicorn[standard]>=0.29.0
```

- [ ] **Step 2: 安装新依赖**

```bash
cd /Users/tongqianwen/ExpProjects/learn/web-fetch
.venv/bin/pip install fastapi>=0.111.0 "uvicorn[standard]>=0.29.0" -q
```

预期：无错误，输出 `Successfully installed ...`

- [ ] **Step 3: 修改 cli.py**

**3a. 在文件顶部现有 import 块之后**，找到：

```python
import asyncio
from pathlib import Path
from typing import Optional
```

替换为：

```python
import asyncio
import os
import signal
import subprocess
import sys
import time
import webbrowser
from pathlib import Path
from typing import Optional
```

**3b. 在 `search` 命令的参数列表中**，在 `fans_max` 参数之后（`fans_max` 的 `typer.Option` 行结尾）追加两个参数：

找到：

```python
    fans_max: int = typer.Option(
        50000, "--fans-max",
        help="低粉爆款模式：粉丝数低于此值才标记为爆款（默认 5 万）",
    ),
) -> None:
    """搜索近 N 天内点赞最多的小红书帖子。加 --viral 可找低粉爆款。"""
```

替换为：

```python
    fans_max: int = typer.Option(
        50000, "--fans-max",
        help="低粉爆款模式：粉丝数低于此值才标记为爆款（默认 5 万）",
    ),
    deep: bool = typer.Option(
        False, "--deep",
        help="深度模式：真实点击抓取帖子正文、评论和作者主页（较慢）",
    ),
    force_refetch: bool = typer.Option(
        False, "--force-refetch",
        help="深度模式：强制重新抓取已有数据",
    ),
) -> None:
    """搜索近 N 天内点赞最多的小红书帖子。加 --viral 可找低粉爆款；加 --deep 抓取完整正文。"""
```

**3c. 在 `search` 命令内，**找到：

```python
    if html and notes:
        path = display.export_html(notes, keyword, days, viral_mode=viral)
        console.print(f"[green]✅ HTML 已导出：[/green][dim]{path}[/dim]\n")
```

在其之后追加（保持相同缩进）：

```python
    if deep and notes:
        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            transient=True,
        ) as progress:
            progress.add_task(
                f"深度抓取 {len(notes)} 篇帖子（正文+评论+作者）…", total=None
            )
            asyncio.run(
                scraper.deep_fetch_notes(notes, keyword=keyword, force_refetch=force_refetch)
            )
```

**3d. 在 `history` 命令之后**（`if __name__ == "__main__":` 之前）追加 `serve` 命令：

```python

serve_app = typer.Typer(help="本地 Web 服务管理")
app.add_typer(serve_app, name="serve")

_PID_FILE = Path.home() / ".xhs" / "server.pid"


@serve_app.command(name="start")
def serve_start(
    port: int = typer.Option(8765, "--port", "-p", help="监听端口"),
    no_open: bool = typer.Option(False, "--no-open", help="不自动打开浏览器"),
) -> None:
    """后台启动本地 Web 服务（http://localhost:<port>）。"""
    if _PID_FILE.exists():
        pid = int(_PID_FILE.read_text().strip())
        try:
            os.kill(pid, 0)
            console.print(
                f"[yellow]服务已在运行中（PID {pid}），"
                f"访问 http://localhost:{port}[/yellow]\n"
            )
            return
        except OSError:
            _PID_FILE.unlink(missing_ok=True)

    web_dir = Path(__file__).parent
    proc = subprocess.Popen(
        [
            sys.executable, "-m", "uvicorn", "web.server:app",
            "--host", "127.0.0.1",
            "--port", str(port),
            "--log-level", "warning",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        cwd=str(web_dir),
    )
    _PID_FILE.parent.mkdir(parents=True, exist_ok=True)
    _PID_FILE.write_text(str(proc.pid))

    console.print(f"[green]✅ Web 服务启动中…[/green]")
    time.sleep(1.5)

    if not no_open:
        webbrowser.open(f"http://localhost:{port}")

    console.print(
        f"[green]🌐 http://localhost:{port}[/green]\n"
        f"[dim]   PID: {proc.pid}  |  停止: python cli.py serve stop[/dim]\n"
    )


@serve_app.command(name="stop")
def serve_stop() -> None:
    """停止后台 Web 服务。"""
    if not _PID_FILE.exists():
        console.print("[yellow]没有运行中的 Web 服务。[/yellow]\n")
        return
    pid = int(_PID_FILE.read_text().strip())
    try:
        os.kill(pid, signal.SIGTERM)
        _PID_FILE.unlink(missing_ok=True)
        console.print(f"[green]✅ Web 服务已停止（PID {pid}）。[/green]\n")
    except OSError:
        _PID_FILE.unlink(missing_ok=True)
        console.print("[yellow]服务已不在运行，PID 文件已清理。[/yellow]\n")
```

- [ ] **Step 4: 语法检查**

```bash
cd /Users/tongqianwen/ExpProjects/learn/web-fetch
.venv/bin/python -c "import cli; print('OK')"
.venv/bin/python cli.py --help
.venv/bin/python cli.py serve --help
```

预期：显示命令帮助，包含 `start` 和 `stop` 子命令，无报错

- [ ] **Step 5: Commit**

```bash
git add cli.py requirements.txt
git commit -m "feat(cli): add --deep/--force-refetch to search; add serve start/stop

Co-Authored-By: Claude Opus 4.8 (1M context) <noreply@anthropic.com>"
```

---

### Task 4: Web API — FastAPI 后端

**Files:**
- Create: `web/__init__.py`
- Create: `web/server.py`
- Create: `web/api.py`
- Create: `tests/test_web_api.py`

**Interfaces:**
- Consumes: `storage.get_keywords_stats()`, `storage.get_notes_for_web()`, `storage.get_note_detail()`
- Produces:
  - `GET /api/keywords` → `list[{keyword, note_count, last_searched_at}]`
  - `GET /api/notes?keyword=X` → `list[{note_id, title, cover_url, likes, ...}]`
  - `GET /api/note/{note_id}` → `{note, author, comments}`
  - `GET /` → `index.html`

- [ ] **Step 1: 写失败测试**

创建 `tests/test_web_api.py`：

```python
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
```

- [ ] **Step 2: 运行测试，确认失败**

```bash
cd /Users/tongqianwen/ExpProjects/learn/web-fetch
.venv/bin/python -m pytest tests/test_web_api.py -v 2>&1 | head -20
```

预期：`ModuleNotFoundError: No module named 'web'`

- [ ] **Step 3: 创建 web/__init__.py**

```bash
mkdir -p /Users/tongqianwen/ExpProjects/learn/web-fetch/web/static
touch /Users/tongqianwen/ExpProjects/learn/web-fetch/web/__init__.py
```

- [ ] **Step 4: 创建 web/api.py**

```python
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
```

- [ ] **Step 5: 创建 web/server.py**

```python
"""
web/server.py — FastAPI application entry point.

Run with:
  uvicorn web.server:app --host 127.0.0.1 --port 8765
"""

import sys
from pathlib import Path
from fastapi import FastAPI
from fastapi.responses import FileResponse
from web.api import router

app = FastAPI(title="XHS Search History", docs_url=None, redoc_url=None)
app.include_router(router, prefix="/api")

_STATIC_DIR = Path(__file__).parent / "static"


@app.get("/")
def index() -> FileResponse:
    """Serve the single-page frontend."""
    return FileResponse(str(_STATIC_DIR / "index.html"))
```

- [ ] **Step 6: 创建占位 web/static/index.html（供测试通过）**

```html
<!DOCTYPE html><html><head><title>XHS</title></head><body>loading…</body></html>
```

```bash
echo '<!DOCTYPE html><html><head><title>XHS</title></head><body>loading…</body></html>' \
  > /Users/tongqianwen/ExpProjects/learn/web-fetch/web/static/index.html
```

- [ ] **Step 7: 运行测试，确认通过**

```bash
cd /Users/tongqianwen/ExpProjects/learn/web-fetch
.venv/bin/python -m pytest tests/test_web_api.py -v
```

预期（全部 PASSED）：
```
tests/test_web_api.py::test_get_keywords PASSED
tests/test_web_api.py::test_get_keywords_fields PASSED
tests/test_web_api.py::test_get_notes PASSED
tests/test_web_api.py::test_get_notes_missing_keyword PASSED
tests/test_web_api.py::test_get_note_detail PASSED
tests/test_web_api.py::test_get_note_detail_not_found PASSED
tests/test_web_api.py::test_index_html PASSED
```

- [ ] **Step 8: Commit**

```bash
git add web/ tests/test_web_api.py
git commit -m "feat(web): add FastAPI server with 3 JSON endpoints

Co-Authored-By: Claude Opus 4.8 (1M context) <noreply@anthropic.com>"
```

---

### Task 5: 前端 — web/static/index.html

**Files:**
- Overwrite: `web/static/index.html`

> 无自动化测试；通过 `serve start` 手动验证。

- [ ] **Step 1: 写完整前端**

用以下内容覆盖 `web/static/index.html`：

```html
<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>小红书搜索记录</title>
  <style>
    :root {
      --bg: #0f0f0f; --surface: #1a1a1a; --surface2: #242424;
      --border: #2e2e2e; --text: #e8e8e8; --dim: #888;
      --accent: #ff2d55; --accent-dim: rgba(255,45,85,.15);
    }
    * { box-sizing: border-box; margin: 0; padding: 0; }
    body { background: var(--bg); color: var(--text);
           font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
           min-height: 100vh; }

    /* ── header ── */
    header { padding: 16px 24px; border-bottom: 1px solid var(--border);
             display: flex; align-items: center; gap: 14px; position: sticky;
             top: 0; background: var(--bg); z-index: 50; }
    #back-btn { cursor: pointer; color: var(--accent); font-size: 14px;
                display: none; user-select: none; }
    #back-btn:hover { text-decoration: underline; }
    header h1 { font-size: 16px; font-weight: 600; }

    /* ── main ── */
    main { padding: 24px; max-width: 1200px; margin: 0 auto; }
    .loading { text-align: center; padding: 80px 0; color: var(--dim); font-size: 14px; }

    /* ── grids ── */
    .kw-grid { display: grid;
               grid-template-columns: repeat(auto-fill, minmax(180px, 1fr)); gap: 14px; }
    .note-grid { display: grid;
                 grid-template-columns: repeat(auto-fill, minmax(200px, 1fr)); gap: 14px; }

    /* ── keyword card ── */
    .kw-card { background: var(--surface); border-radius: 12px; padding: 20px;
               cursor: pointer; transition: transform .15s, box-shadow .15s;
               border: 1px solid transparent; }
    .kw-card:hover { transform: translateY(-2px);
                     box-shadow: 0 6px 20px rgba(0,0,0,.4);
                     border-color: var(--border); }
    .kw-card .kw-name { font-size: 20px; font-weight: 700; margin-bottom: 8px; }
    .kw-card .kw-meta { font-size: 12px; color: var(--dim); line-height: 1.6; }

    /* ── note card ── */
    .note-card { background: var(--surface); border-radius: 12px; overflow: hidden;
                 cursor: pointer; transition: transform .15s, box-shadow .15s;
                 border: 1px solid transparent; }
    .note-card:hover { transform: translateY(-2px); box-shadow: 0 6px 20px rgba(0,0,0,.4); }
    .note-card.deep { border-color: var(--accent); }
    .note-card .cover { width: 100%; aspect-ratio: 3/4; object-fit: cover;
                        background: var(--surface2); display: block; }
    .note-card .cover-placeholder { width: 100%; aspect-ratio: 3/4; background: var(--surface2); }
    .note-card .info { padding: 10px 12px 12px; }
    .note-card .note-title { font-size: 13px; font-weight: 500; line-height: 1.45;
                              margin-bottom: 7px; display: -webkit-box;
                              -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
    .note-card .stats { display: flex; gap: 8px; font-size: 12px; color: var(--dim); flex-wrap: wrap; }
    .note-card .note-author { margin-top: 6px; font-size: 11px; color: var(--dim); }
    .badge { font-size: 10px; padding: 1px 5px; border-radius: 4px;
             background: var(--accent); color: #fff; margin-left: 5px;
             vertical-align: middle; }

    /* ── drawer overlay ── */
    .overlay { position: fixed; inset: 0; background: rgba(0,0,0,.55);
               z-index: 100; display: none; }
    .overlay.open { display: block; }

    /* ── drawer ── */
    .drawer { position: fixed; right: 0; top: 0; bottom: 0;
              width: min(620px, 100vw); background: var(--surface);
              z-index: 101; overflow-y: auto;
              transform: translateX(100%); transition: transform .25s ease;
              box-shadow: -8px 0 32px rgba(0,0,0,.5); }
    .drawer.open { transform: translateX(0); }
    .drawer-header { padding: 14px 18px; border-bottom: 1px solid var(--border);
                     display: flex; justify-content: space-between; align-items: center;
                     position: sticky; top: 0; background: var(--surface); z-index: 1; }
    .drawer-header span { font-weight: 600; font-size: 14px; }
    .close-btn { background: none; border: none; color: var(--dim);
                 font-size: 20px; cursor: pointer; line-height: 1; padding: 2px 4px; }
    .close-btn:hover { color: var(--text); }

    /* ── carousel ── */
    .carousel { position: relative; background: #000; min-height: 200px; }
    .carousel img { width: 100%; max-height: 420px; object-fit: contain; display: block; }
    .car-btn { position: absolute; top: 50%; transform: translateY(-50%);
               background: rgba(0,0,0,.5); border: none; color: #fff;
               font-size: 22px; padding: 8px 12px; cursor: pointer; z-index: 2; }
    .car-btn.prev { left: 0; border-radius: 0 4px 4px 0; }
    .car-btn.next { right: 0; border-radius: 4px 0 0 4px; }
    .car-counter { position: absolute; bottom: 8px; right: 10px;
                   background: rgba(0,0,0,.6); color: #fff;
                   font-size: 11px; padding: 2px 7px; border-radius: 10px; }

    /* ── sections ── */
    .sec { padding: 16px 18px; border-bottom: 1px solid var(--border); }
    .sec-label { font-size: 11px; color: var(--dim); text-transform: uppercase;
                 letter-spacing: .6px; margin-bottom: 12px; }
    .note-body { font-size: 14px; line-height: 1.75; white-space: pre-wrap;
                 word-break: break-word; }
    .note-stats { margin-top: 10px; font-size: 12px; color: var(--dim); }

    /* ── author block ── */
    .author-row { display: flex; gap: 12px; align-items: flex-start; }
    .author-av { width: 46px; height: 46px; border-radius: 50%; object-fit: cover;
                 background: var(--surface2); flex-shrink: 0; }
    .author-name { font-weight: 600; font-size: 14px; margin-bottom: 3px; }
    .author-bio { font-size: 12px; color: var(--dim); line-height: 1.5; }
    .author-counts { display: flex; gap: 18px; margin-top: 10px; }
    .author-count .num { font-weight: 600; font-size: 15px; }
    .author-count .lbl { font-size: 11px; color: var(--dim); }
    .recent-grid { display: grid; grid-template-columns: repeat(4, 1fr);
                   gap: 8px; margin-top: 14px; }
    .recent-item img { width: 100%; aspect-ratio: 1; object-fit: cover;
                       border-radius: 6px; background: var(--surface2); display: block; }
    .recent-item .r-title { font-size: 11px; color: var(--dim); margin-top: 4px;
                             display: -webkit-box; -webkit-line-clamp: 2;
                             -webkit-box-orient: vertical; overflow: hidden; }

    /* ── comments ── */
    .comment { padding: 10px 0; border-bottom: 1px solid var(--border); }
    .comment:last-child { border-bottom: none; }
    .c-header { display: flex; justify-content: space-between;
                align-items: baseline; margin-bottom: 4px; }
    .c-author { font-size: 13px; font-weight: 500; }
    .c-meta { font-size: 11px; color: var(--dim); }
    .c-text { font-size: 13px; line-height: 1.55; }

    /* ── external link ── */
    .ext-btn { display: inline-flex; align-items: center; gap: 5px;
               font-size: 12px; color: var(--accent); text-decoration: none;
               border: 1px solid var(--accent); padding: 5px 10px; border-radius: 6px; }
    .ext-btn:hover { background: var(--accent-dim); }

    /* ── no-deep notice ── */
    .no-deep { font-size: 13px; color: var(--dim); line-height: 1.6; }
    .no-deep code { background: var(--surface2); padding: 1px 5px; border-radius: 4px; font-size: 12px; }
  </style>
</head>
<body>

<header>
  <span id="back-btn" onclick="goHome()">← 返回</span>
  <h1 id="page-title">小红书搜索记录</h1>
</header>

<main id="main">
  <div class="loading">加载中…</div>
</main>

<div class="overlay" id="overlay" onclick="closeDrawer()"></div>
<div class="drawer" id="drawer">
  <div class="drawer-header">
    <span>帖子详情</span>
    <button class="close-btn" onclick="closeDrawer()">✕</button>
  </div>
  <div id="drawer-body"></div>
</div>

<script>
/* ── state ── */
let currentKeyword = '';
let carImages = [];
let carIdx = 0;

/* ── dom refs ── */
const mainEl    = document.getElementById('main');
const backBtn   = document.getElementById('back-btn');
const pageTitle = document.getElementById('page-title');
const overlay   = document.getElementById('overlay');
const drawer    = document.getElementById('drawer');
const drawerBody = document.getElementById('drawer-body');

/* ── init ── */
loadKeywords();

/* ── navigation ── */
function goHome() {
  currentKeyword = '';
  backBtn.style.display = 'none';
  pageTitle.textContent = '小红书搜索记录';
  loadKeywords();
}

function closeDrawer() {
  drawer.classList.remove('open');
  overlay.classList.remove('open');
}

/* ── pages ── */
async function loadKeywords() {
  mainEl.innerHTML = '<div class="loading">加载中…</div>';
  const data = await api('/api/keywords');
  if (!data.length) {
    mainEl.innerHTML = '<div class="loading">暂无搜索记录，请先运行 <code>python cli.py search "关键词"</code></div>';
    return;
  }
  mainEl.innerHTML = '<div class="kw-grid" id="kw-grid"></div>';
  data.forEach(kw => {
    const card = el('div', 'kw-card');
    card.innerHTML = `
      <div class="kw-name">${esc(kw.keyword)}</div>
      <div class="kw-meta">${kw.note_count} 条帖子</div>
      <div class="kw-meta">${(kw.last_searched_at || '').slice(0, 10)}</div>`;
    card.onclick = () => loadNotes(kw.keyword);
    document.getElementById('kw-grid').appendChild(card);
  });
}

async function loadNotes(keyword) {
  currentKeyword = keyword;
  backBtn.style.display = 'inline';
  pageTitle.textContent = `"${keyword}" 的热帖`;
  mainEl.innerHTML = '<div class="loading">加载中…</div>';
  const data = await api(`/api/notes?keyword=${encodeURIComponent(keyword)}`);
  if (!data.length) {
    mainEl.innerHTML = '<div class="loading">暂无数据</div>';
    return;
  }
  mainEl.innerHTML = '<div class="note-grid" id="note-grid"></div>';
  const grid = document.getElementById('note-grid');
  data.forEach(note => {
    const card = el('div', 'note-card' + (note.deep_fetched_at ? ' deep' : ''));
    const coverHtml = note.cover_url
      ? `<img class="cover" src="${esc(note.cover_url)}" loading="lazy" onerror="this.classList.add('hidden')">`
      : `<div class="cover-placeholder"></div>`;
    card.innerHTML = `
      ${coverHtml}
      <div class="info">
        <div class="note-title">${esc(note.title || '（无标题）')}${note.deep_fetched_at ? '<span class="badge">详情</span>' : ''}</div>
        <div class="stats">
          <span>❤️ ${fmt(note.likes)}</span>
          <span>⭐ ${fmt(note.collects)}</span>
          <span>💬 ${fmt(note.comments_count)}</span>
        </div>
        <div class="note-author">@${esc(note.author_nickname || '—')} · ${note.published_at || ''}</div>
      </div>`;
    card.onclick = () => openNote(note);
    grid.appendChild(card);
  });
}

async function openNote(note) {
  drawerBody.innerHTML = '<div class="loading">加载中…</div>';
  drawer.classList.add('open');
  overlay.classList.add('open');

  if (!note.deep_fetched_at) {
    drawerBody.innerHTML = `
      <div class="sec">
        <div style="margin-bottom:12px">
          <a class="ext-btn" href="${esc(note.url)}" target="_blank">在小红书查看 ↗</a>
        </div>
        <p class="no-deep">该帖子尚未深度抓取。<br>
        运行 <code>python cli.py search "${esc(currentKeyword)}" --deep</code> 可获取正文、评论和作者信息。</p>
      </div>`;
    return;
  }

  const data = await api(`/api/note/${encodeURIComponent(note.note_id)}`);
  if (!data || !data.note) {
    drawerBody.innerHTML = '<div class="sec"><p class="no-deep">加载失败</p></div>';
    return;
  }
  renderDetail(data, note.url);
}

function renderDetail(data, fallbackUrl) {
  const { note, author, comments } = data;
  carImages = (() => {
    try { return JSON.parse(note.image_urls || '[]'); } catch { return []; }
  })();
  carIdx = 0;

  let html = '';

  /* carousel */
  if (carImages.length) {
    html += `<div class="carousel" id="car">
      <img id="car-img" src="${esc(carImages[0])}" onerror="this.style.display='none'">
      ${carImages.length > 1 ? `
        <button class="car-btn prev" onclick="carPrev()">‹</button>
        <button class="car-btn next" onclick="carNext()">›</button>
        <span class="car-counter" id="car-cnt">1/${carImages.length}</span>` : ''}
    </div>`;
  }

  /* content */
  html += `<div class="sec">
    <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:12px;gap:10px">
      <strong style="font-size:15px;line-height:1.4">${esc(note.title || '（无标题）')}</strong>
      <a class="ext-btn" href="${esc(note.url || fallbackUrl)}" target="_blank" style="flex-shrink:0">查看原帖 ↗</a>
    </div>
    <div class="note-body">${esc(note.content || '（正文为空）')}</div>
    <div class="note-stats">❤️ ${fmt(note.likes)} &nbsp;⭐ ${fmt(note.collects)} &nbsp;💬 ${fmt(note.comments_count)} &nbsp;· ${note.published_at || ''}</div>
  </div>`;

  /* author */
  if (author) {
    const recentParsed = author.recent_notes_parsed || [];
    const recentHtml = recentParsed.slice(0, 8).map(n => `
      <div class="recent-item">
        <img src="${esc(n.cover_url || '')}" loading="lazy" onerror="this.style.opacity='.3'">
        <div class="r-title">${esc(n.title || '')}</div>
      </div>`).join('');

    html += `<div class="sec">
      <div class="sec-label">作者</div>
      <div class="author-row">
        <img class="author-av" src="${esc(author.avatar_url || '')}" onerror="this.src=''">
        <div style="flex:1">
          <div class="author-name">@${esc(author.nickname || '—')}</div>
          <div class="author-bio">${esc(author.bio || '')}</div>
          <div class="author-counts">
            <div class="author-count"><div class="num">${fmt(author.fans)}</div><div class="lbl">粉丝</div></div>
            <div class="author-count"><div class="num">${fmt(author.following)}</div><div class="lbl">关注</div></div>
            <div class="author-count"><div class="num">${fmt(author.likes_received)}</div><div class="lbl">获赞</div></div>
          </div>
        </div>
      </div>
      ${recentHtml ? `<div class="recent-grid">${recentHtml}</div>` : ''}
    </div>`;
  }

  /* comments */
  if (comments && comments.length) {
    const cHtml = comments.map(c => `
      <div class="comment">
        <div class="c-header">
          <span class="c-author">${esc(c.author_name || '匿名')}</span>
          <span class="c-meta">${esc(c.created_at || '')}${c.likes ? ' · ❤️ ' + c.likes : ''}</span>
        </div>
        <div class="c-text">${esc(c.content || '')}</div>
      </div>`).join('');
    html += `<div class="sec">
      <div class="sec-label">评论（${comments.length} 条）</div>
      ${cHtml}
    </div>`;
  }

  drawerBody.innerHTML = html;
}

/* ── carousel controls ── */
function carPrev() {
  if (!carImages.length) return;
  carIdx = (carIdx - 1 + carImages.length) % carImages.length;
  document.getElementById('car-img').src = carImages[carIdx];
  document.getElementById('car-cnt').textContent = `${carIdx + 1}/${carImages.length}`;
}
function carNext() {
  if (!carImages.length) return;
  carIdx = (carIdx + 1) % carImages.length;
  document.getElementById('car-img').src = carImages[carIdx];
  document.getElementById('car-cnt').textContent = `${carIdx + 1}/${carImages.length}`;
}

/* ── keyboard nav ── */
document.addEventListener('keydown', e => {
  if (e.key === 'Escape') closeDrawer();
  if (e.key === 'ArrowLeft')  carPrev();
  if (e.key === 'ArrowRight') carNext();
});

/* ── helpers ── */
async function api(url) {
  try {
    const r = await fetch(url);
    if (!r.ok) return Array.isArray(await r.json()) ? [] : {};
    return r.json();
  } catch { return []; }
}
function el(tag, cls) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  return e;
}
function esc(s) {
  return (s || '').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
}
function fmt(n) {
  if (n == null || n < 0) return '—';
  if (n >= 10000) return (n / 10000).toFixed(1) + '万';
  return String(n);
}
</script>
</body>
</html>
```

- [ ] **Step 2: 确认测试仍然通过**

```bash
cd /Users/tongqianwen/ExpProjects/learn/web-fetch
.venv/bin/python -m pytest tests/ -v
```

预期：所有测试 PASSED（`index.html` 已不是占位文件，但测试只检查 `text/html` content-type）

- [ ] **Step 3: 手动验证**

```bash
# 启动服务
cd /Users/tongqianwen/ExpProjects/learn/web-fetch
.venv/bin/python cli.py serve start
# 浏览器自动打开 http://localhost:8765
# 验证：
# 1. 首页显示关键词卡片（从已有历史数据读取）
# 2. 点击关键词 → 帖子列表
# 3. 点击帖子 → 提示"尚未深度抓取"
# 停止服务
.venv/bin/python cli.py serve stop
```

- [ ] **Step 4: Commit**

```bash
git add web/static/index.html
git commit -m "feat(web): add single-file frontend with keyword/note/detail views

Co-Authored-By: Claude Opus 4.8 (1M context) <noreply@anthropic.com>"
```

---

### Task 6: 集成验收

> 全部代码已落地。本 task 跑完整流程，确认各组件协同工作。

- [ ] **Step 1: 运行全量测试**

```bash
cd /Users/tongqianwen/ExpProjects/learn/web-fetch
.venv/bin/python -m pytest tests/ -v
```

预期：所有测试 PASSED，无 WARNING

- [ ] **Step 2: 验证 CLI help 完整**

```bash
.venv/bin/python cli.py --help
.venv/bin/python cli.py search --help   # 应包含 --deep, --force-refetch
.venv/bin/python cli.py serve --help    # 应包含 start, stop
.venv/bin/python cli.py serve start --help
```

- [ ] **Step 3: 端到端深度抓取测试（需已登录）**

```bash
# 用已有关键词只抓 2 篇（快速验证）
.venv/bin/python cli.py search "写作" --days 30 --top 2 --deep
# 预期：弹出浏览器窗口，逐帖打印抓取结果，写入数据库
```

- [ ] **Step 4: Web 服务验证**

```bash
.venv/bin/python cli.py serve start
# 浏览器打开后：
# ① 首页显示关键词列表
# ② 点「写作」→ 帖子卡片，深度抓取的帖子有「详情」badge
# ③ 点详情帖子 → 抽屉展开，显示正文/评论/作者信息
# ④ 点非深度帖子 → 提示「尚未深度抓取」
# ⑤ Esc 键关闭抽屉
# ⑥ 图片多张时，← → 键或按钮切换图片
.venv/bin/python cli.py serve stop
```

- [ ] **Step 5: 更新 README.md**

在 README 的「所有命令一览」表格中追加两行，在「常见问题」之前插入「深度抓取」节：

找到：

```markdown
| `history "关键词"` | 查看该关键词的历史搜索记录 |
```

替换为：

```markdown
| `history "关键词"` | 查看该关键词的历史搜索记录 |
| `search "关键词" --deep` | 深度模式：抓取帖子正文、评论、作者主页 |
| `serve start` | 启动本地 Web 服务（默认端口 8765） |
| `serve stop` | 停止 Web 服务 |
```

在「## 常见问题」之前插入：

```markdown
## 深度抓取（`--deep` 模式）

```bash
# 搜索 + 深度抓取正文/评论/作者（较慢，每篇帖子间隔 8~15 秒）
.venv/bin/python cli.py search "写作" --days 30 --deep

# 强制重新抓取已有数据
.venv/bin/python cli.py search "写作" --days 30 --deep --force-refetch
```

深度抓取会打开可见浏览器窗口（用于规避风控），可最小化后继续使用电脑。
抓取结果保存到 `~/.xhs/history.db`（`notes` / `authors` / `comments` 三张表）。

## 本地 Web 服务

```bash
# 启动（默认端口 8765，自动打开浏览器）
.venv/bin/python cli.py serve start

# 指定端口，不自动打开浏览器
.venv/bin/python cli.py serve start --port 9000 --no-open

# 停止
.venv/bin/python cli.py serve stop
```

Web 服务在后台运行，提供：
- **首页**：所有搜索过的关键词卡片
- **帖子列表**：点击关键词查看热帖，带封面图和数据
- **详情抽屉**：点击已深度抓取的帖子，展开正文、作者信息、评论
```

- [ ] **Step 6: 最终 commit**

```bash
git add README.md
git commit -m "docs: update README with --deep and serve commands

Co-Authored-By: Claude Opus 4.8 (1M context) <noreply@anthropic.com>"
```
