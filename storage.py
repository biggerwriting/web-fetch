"""
storage.py — SQLite-backed history for search results.

Database file: ~/.xhs/history.db
Each `xhs search` run that returns results is persisted as one row.
`xhs history` reads these rows back for trend comparison.
"""

import json
import sqlite3
from datetime import datetime
from pathlib import Path

DB_PATH = Path.home() / ".xhs" / "history.db"


def _connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _init() -> None:
    with _connect() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS searches (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                keyword    TEXT    NOT NULL,
                days       INTEGER NOT NULL,
                top        INTEGER NOT NULL,
                fetched_at TEXT    NOT NULL,
                results    TEXT    NOT NULL   -- JSON array
            )
            """
        )


def save(keyword: str, days: int, top: int, notes: list[dict]) -> None:
    """Persist one search run to the database."""
    _init()
    with _connect() as conn:
        conn.execute(
            "INSERT INTO searches (keyword, days, top, fetched_at, results) "
            "VALUES (?, ?, ?, ?, ?)",
            (
                keyword,
                days,
                top,
                datetime.now().isoformat(timespec="seconds"),
                json.dumps(notes, ensure_ascii=False),
            ),
        )


def list_keywords() -> list[dict]:
    """Return all searched keywords with search count and last search time."""
    _init()
    with _connect() as conn:
        rows = conn.execute(
            "SELECT keyword, COUNT(*) as count, MAX(fetched_at) as last_at "
            "FROM searches GROUP BY keyword ORDER BY last_at DESC"
        ).fetchall()
    return [
        {"keyword": r["keyword"], "count": r["count"], "last_at": r["last_at"]}
        for r in rows
    ]


def load(keyword: str, limit: int = 5) -> list[dict]:
    """Return the `limit` most recent search runs for `keyword`."""
    _init()
    with _connect() as conn:
        rows = conn.execute(
            "SELECT fetched_at, days, top, results "
            "FROM searches WHERE keyword = ? "
            "ORDER BY id DESC LIMIT ?",
            (keyword, limit),
        ).fetchall()

    return [
        {
            "fetched_at": row["fetched_at"],
            "days": row["days"],
            "top": row["top"],
            "notes": json.loads(row["results"]),
        }
        for row in rows
    ]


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
                user_id           TEXT PRIMARY KEY,
                nickname          TEXT NOT NULL DEFAULT '',
                avatar_url        TEXT NOT NULL DEFAULT '',
                bio               TEXT NOT NULL DEFAULT '',
                fans              INTEGER NOT NULL DEFAULT -1,
                following         INTEGER NOT NULL DEFAULT 0,
                likes_received    INTEGER NOT NULL DEFAULT 0,
                recent_notes      TEXT NOT NULL DEFAULT '[]',
                fetched_at        TEXT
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
        # Migration: add likes_fans_ratio column if missing, then backfill
        try:
            conn.execute(
                "ALTER TABLE authors ADD COLUMN likes_fans_ratio REAL NOT NULL DEFAULT 0"
            )
            # Backfill all existing rows immediately after adding the column
            conn.execute(
                """
                UPDATE authors
                SET likes_fans_ratio = CASE
                    WHEN fans > 0 AND likes_received > 0
                        THEN ROUND(CAST(likes_received AS REAL) / fans, 2)
                    ELSE 0
                END
                """
            )
        except Exception:
            pass  # column already exists — nothing to do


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
                    note.get("keyword", "") or "",
                    note.get("title", "") or "",
                    note.get("content", "") or "",
                    json.dumps(note.get("image_urls", []) or [], ensure_ascii=False),
                    note.get("cover_url", "") or "",
                    note.get("likes", 0) or 0,
                    note.get("collects", 0) or 0,
                    note.get("comments_count", 0) or 0,
                    note.get("published_at", "") or "",
                    note.get("author_user_id", "") or "",
                    note.get("author_nickname", "") or "",
                    note.get("author_avatar", "") or "",
                    note.get("url", "") or "",
                    note.get("deep_fetched_at"),
                ),
            )


def _calc_likes_fans_ratio(likes_received: int, fans: int) -> float:
    """赞粉比 = 作者总获赞 / 粉丝数，保留 2 位小数。未知粉丝时返回 0。"""
    if fans > 0 and likes_received > 0:
        return round(likes_received / fans, 2)
    return 0.0


def save_author(author: dict) -> None:
    """Insert or replace an author record (including likes_fans_ratio)."""
    _init_deep_tables()
    fans           = author.get("fans", -1)
    likes_received = author.get("likes_received", 0)
    ratio          = _calc_likes_fans_ratio(likes_received, fans)

    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO authors (
                user_id, nickname, avatar_url, bio, fans, following,
                likes_received, recent_notes, fetched_at, likes_fans_ratio
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                nickname         = excluded.nickname,
                avatar_url       = excluded.avatar_url,
                bio              = excluded.bio,
                fans             = excluded.fans,
                following        = excluded.following,
                likes_received   = excluded.likes_received,
                recent_notes     = excluded.recent_notes,
                fetched_at       = excluded.fetched_at,
                likes_fans_ratio = excluded.likes_fans_ratio
            """,
            (
                author["user_id"],
                author.get("nickname", ""),
                author.get("avatar_url", ""),
                author.get("bio", ""),
                fans,
                author.get("following", 0),
                likes_received,
                json.dumps(author.get("recent_notes", []), ensure_ascii=False),
                author.get("fetched_at", datetime.now().isoformat(timespec="seconds")),
                ratio,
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
    """
    Return keyword stats for web API.
    Merges two sources:
      - searches table  (keywords searched via `search` command)
      - notes table     (keywords captured via `browse` command)
    """
    _init()
    _init_deep_tables()
    merged: dict[str, dict] = {}

    with _connect() as conn:
        # Source 1: searches table — one entry per keyword (most recent run)
        for r in conn.execute(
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
            """
        ).fetchall():
            merged[r["keyword"]] = dict(r)

        # Source 2: notes table — keywords from `browse` (simple, non-comma values)
        for r in conn.execute(
            """
            SELECT keyword,
                   COUNT(*)            AS note_count,
                   MAX(deep_fetched_at) AS last_searched_at
            FROM notes
            WHERE deep_fetched_at IS NOT NULL
              AND keyword != ''
              AND instr(keyword, ',') = 0
            GROUP BY keyword
            """
        ).fetchall():
            kw = r["keyword"]
            if kw not in merged:
                merged[kw] = dict(r)
            else:
                # Keep more recent timestamp and max note_count
                existing = merged[kw]
                if (r["last_searched_at"] or "") > (existing["last_searched_at"] or ""):
                    existing["last_searched_at"] = r["last_searched_at"]

    return sorted(
        merged.values(),
        key=lambda x: x.get("last_searched_at") or "",
        reverse=True,
    )


def get_notes_for_web(keyword: str) -> list[dict]:
    """
    Return notes list for a keyword, merging two sources:
      1. Most recent `searches` run (gives rich XHR metadata: likes, cover, etc.)
      2. `notes` table rows where keyword matches (browse-captured notes)
    Notes in both sources are merged; `notes` table always provides deep_fetched_at.
    """
    _init()
    _init_deep_tables()

    result_map: dict[str, dict] = {}

    # Source 1: searches table (most recent run)
    with _connect() as conn:
        row = conn.execute(
            "SELECT results FROM searches WHERE keyword = ? ORDER BY id DESC LIMIT 1",
            (keyword,),
        ).fetchone()
    if row:
        for n in json.loads(row["results"]):
            note_id = n.get("id") or n.get("note_id", "")
            if not note_id:
                continue
            result_map[note_id] = {
                "note_id":        note_id,
                "title":          n.get("title", ""),
                "cover_url":      n.get("cover_url", ""),
                "likes":          n.get("likes", 0),
                "collects":       n.get("collects", 0),
                "comments_count": n.get("comments", 0),
                "published_at":   n.get("published_at", ""),
                "author_nickname":n.get("author", ""),
                "author_user_id": n.get("author_user_id", ""),
                "url":            n.get("url", ""),
                "deep_fetched_at":None,
                "source":         "search",
            }

    # Source 2: notes table (browse-captured + --deep enriched)
    # Match keyword stored as plain value or inside comma-separated list
    with _connect() as conn:
        note_rows = conn.execute(
            """
            SELECT note_id, title, cover_url, likes, collects, comments_count,
                   published_at, author_nickname, author_user_id, url, deep_fetched_at
            FROM notes
            WHERE deep_fetched_at IS NOT NULL
              AND (',' || keyword || ',') LIKE ?
            ORDER BY deep_fetched_at DESC
            """,
            (f"%,{keyword},%",),
        ).fetchall()

    for r in note_rows:
        note_id = r["note_id"]
        if note_id in result_map:
            # Enrich existing entry with deep_fetched_at
            result_map[note_id]["deep_fetched_at"] = r["deep_fetched_at"]
        else:
            # Browse-only note: use what we captured
            result_map[note_id] = {
                "note_id":        note_id,
                "title":          r["title"],
                "cover_url":      r["cover_url"],
                "likes":          r["likes"],
                "collects":       r["collects"],
                "comments_count": r["comments_count"],
                "published_at":   r["published_at"],
                "author_nickname":r["author_nickname"],
                "author_user_id": r["author_user_id"],
                "url":            r["url"],
                "deep_fetched_at":r["deep_fetched_at"],
                "source":         "browse",
            }

    # Enrich with fans count and viral_score from authors table
    author_ids = list({
        n["author_user_id"] for n in result_map.values()
        if n.get("author_user_id")
    })
    fans_map: dict[str, int] = {}
    if author_ids:
        with _connect() as conn:
            ph = ",".join("?" * len(author_ids))
            fans_map = {
                r["user_id"]: r["fans"]
                for r in conn.execute(
                    f"SELECT user_id, fans FROM authors WHERE user_id IN ({ph})",
                    author_ids,
                ).fetchall()
            }
    for note in result_map.values():
        fans = fans_map.get(note.get("author_user_id", ""), -1)
        note["fans"] = fans
        total = (note.get("likes") or 0) + (note.get("collects") or 0) + (note.get("comments_count") or 0)
        note["viral_score"] = round(total / fans, 2) if fans > 0 else 0

    # Sort: search-sourced first (have likes/cover), then browse-only by capture time
    return sorted(
        result_map.values(),
        key=lambda n: (n.get("source") == "search", n.get("likes") or 0),
        reverse=True,
    )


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
        if note.get("image_urls"):
            try:
                note["image_urls"] = json.loads(note["image_urls"])
            except (json.JSONDecodeError, TypeError):
                note["image_urls"] = []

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
        author["recent_notes"] = json.loads(author["recent_notes"])

    return {
        "note": note,
        "author": author,
        "comments": [dict(r) for r in comment_rows],
    }


# ── author library ────────────────────────────────────────────────────────────

def save_author_basic(user_id: str, nickname: str, avatar_url: str) -> None:
    """INSERT OR IGNORE — never overwrites fans/bio already captured by hover_card."""
    _init_deep_tables()
    with _connect() as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO authors
                (user_id, nickname, avatar_url, bio, fans, following,
                 likes_received, recent_notes, fetched_at)
            VALUES (?, ?, ?, '', -1, 0, 0, '[]', datetime('now'))
            """,
            (user_id, nickname, avatar_url),
        )


def get_all_authors() -> list[dict]:
    """Return all authors with note count, sorted by fans desc (unknown last)."""
    _init_deep_tables()
    with _connect() as conn:
        rows = conn.execute(
            """
            SELECT a.user_id, a.nickname, a.avatar_url, a.bio,
                   a.fans, a.following, a.likes_received, a.fetched_at,
                   COUNT(n.note_id) AS note_count
            FROM   authors a
            LEFT   JOIN notes n
                   ON  n.author_user_id = a.user_id
                   AND n.deep_fetched_at IS NOT NULL
            WHERE  a.user_id != ''
            GROUP  BY a.user_id
            ORDER  BY CASE WHEN a.fans < 0 THEN 9999999999 ELSE -a.fans END
            """
        ).fetchall()
    return [dict(r) for r in rows]


def get_author_notes(user_id: str) -> dict:
    """Return author profile + all their captured notes (with viral_score)."""
    _init_deep_tables()
    with _connect() as conn:
        author_row = conn.execute(
            "SELECT * FROM authors WHERE user_id = ?", (user_id,)
        ).fetchone()
        if not author_row:
            return {}

        author = dict(author_row)
        if author.get("recent_notes"):
            try:
                author["recent_notes"] = json.loads(author["recent_notes"])
            except (json.JSONDecodeError, TypeError):
                author["recent_notes"] = []

        note_rows = conn.execute(
            """
            SELECT note_id, title, cover_url, likes, collects, comments_count,
                   published_at, deep_fetched_at, url, keyword
            FROM   notes
            WHERE  author_user_id = ?
            ORDER  BY likes DESC, deep_fetched_at DESC
            """,
            (user_id,),
        ).fetchall()

    fans = author.get("fans", -1)
    notes = []
    for r in note_rows:
        n = dict(r)
        total = (n.get("likes") or 0) + (n.get("collects") or 0) + (n.get("comments_count") or 0)
        n["fans"]            = fans
        n["author_nickname"] = author.get("nickname", "")
        n["author_user_id"]  = user_id
        n["viral_score"]     = round(total / fans, 2) if fans > 0 else 0
        notes.append(n)

    return {"author": author, "notes": notes}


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

    Note: deletion age is approximated by capture age since there is no
    `deleted_at` column.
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


# ═══════════════════════════════════════════════════════════════════════════════
# Image Cache — 本地图片缓存索引
# ═══════════════════════════════════════════════════════════════════════════════

def _init_image_cache_table() -> None:
    with _connect() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS image_cache (
                url_hash       TEXT PRIMARY KEY,
                local_filename TEXT NOT NULL,
                original_url   TEXT NOT NULL,
                cached_at      TEXT NOT NULL
            )
        """)


def save_image_cache(url: str, filename: str) -> None:
    """Record that `url` has been cached as `filename`. Idempotent."""
    import hashlib
    url_hash = hashlib.md5(url.encode()).hexdigest()[:16]
    _init_image_cache_table()
    with _connect() as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO image_cache
                (url_hash, local_filename, original_url, cached_at)
            VALUES (?, ?, ?, datetime('now'))
            """,
            (url_hash, filename, url),
        )


def lookup_image_cache(urls: list[str]) -> dict[str, str]:
    """
    Given a list of CDN URLs, return {cdn_url: local_filename}
    for those that have been cached locally. Missing URLs are absent.
    """
    if not urls:
        return {}
    import hashlib
    _init_image_cache_table()
    hash_to_url = {
        hashlib.md5(u.encode()).hexdigest()[:16]: u
        for u in urls
    }
    placeholders = ",".join("?" * len(hash_to_url))
    with _connect() as conn:
        rows = conn.execute(
            f"SELECT url_hash, local_filename FROM image_cache WHERE url_hash IN ({placeholders})",
            list(hash_to_url.keys()),
        ).fetchall()
    return {
        hash_to_url[row["url_hash"]]: row["local_filename"]
        for row in rows
        if row["url_hash"] in hash_to_url
    }


# ═══════════════════════════════════════════════════════════════════════════════
# History Browser — 浏览历史存储
# ═══════════════════════════════════════════════════════════════════════════════

def _migrate_profile_columns() -> None:
    """Add new columns to xhs_profiles if they don't exist (idempotent)."""
    new_cols = [
        ("red_id",      "TEXT    NOT NULL DEFAULT ''"),
        ("ip_location", "TEXT    NOT NULL DEFAULT ''"),
        ("total_likes", "INTEGER NOT NULL DEFAULT 0"),
        ("gender",      "INTEGER NOT NULL DEFAULT 0"),
    ]
    with _connect() as conn:
        for col, col_def in new_cols:
            try:
                conn.execute(f"ALTER TABLE xhs_profiles ADD COLUMN {col} {col_def}")
            except Exception:
                pass  # column already exists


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
                red_id      TEXT NOT NULL DEFAULT '',
                ip_location TEXT NOT NULL DEFAULT '',
                total_likes INTEGER NOT NULL DEFAULT 0,
                gender      INTEGER NOT NULL DEFAULT 0,
                posts       TEXT NOT NULL DEFAULT '[]',
                captured_at TEXT NOT NULL DEFAULT ''
            );
        """)
    _migrate_profile_columns()  # add new columns to existing DBs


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
    """Insert or replace an author profile (including new extra fields)."""
    _init_history_tables()
    from datetime import datetime
    # Only update non-zero/non-empty fields so a basic stub doesn't overwrite a rich record
    fans        = profile.get("fans", 0) or 0
    following   = profile.get("following", 0) or 0
    total_likes = profile.get("total_likes", 0) or 0
    gender      = profile.get("gender", 0) or 0
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO xhs_profiles
                (user_id, nickname, avatar_url, bio, fans, following,
                 red_id, ip_location, total_likes, gender, posts, captured_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                nickname    = CASE WHEN excluded.nickname    != '' THEN excluded.nickname    ELSE nickname    END,
                avatar_url  = CASE WHEN excluded.avatar_url  != '' THEN excluded.avatar_url  ELSE avatar_url  END,
                bio         = CASE WHEN excluded.bio         != '' THEN excluded.bio         ELSE bio         END,
                fans        = CASE WHEN excluded.fans        >  0  THEN excluded.fans        ELSE fans        END,
                following   = CASE WHEN excluded.following   >  0  THEN excluded.following   ELSE following   END,
                red_id      = CASE WHEN excluded.red_id      != '' THEN excluded.red_id      ELSE red_id      END,
                ip_location = CASE WHEN excluded.ip_location != '' THEN excluded.ip_location ELSE ip_location END,
                total_likes = CASE WHEN excluded.total_likes >  0  THEN excluded.total_likes ELSE total_likes END,
                gender      = CASE WHEN excluded.gender      >  0  THEN excluded.gender      ELSE gender      END,
                captured_at = excluded.captured_at
            """,
            (
                profile["user_id"],
                profile.get("nickname", ""),
                profile.get("avatar_url", ""),
                profile.get("bio", ""),
                fans, following,
                profile.get("red_id", ""),
                profile.get("ip_location", ""),
                total_likes, gender,
                json.dumps(profile.get("posts") or [], ensure_ascii=False),
                datetime.now().isoformat(timespec="seconds"),
            ),
        )


def update_profile_posts(user_id: str, posts: list[dict]) -> None:
    """Update the posts field for a profile, creating a minimal record if none exists."""
    if not user_id:
        return
    _init_history_tables()
    with _connect() as conn:
        # Create a minimal stub if the profile doesn't exist yet
        conn.execute(
            """
            INSERT OR IGNORE INTO xhs_profiles
                (user_id, captured_at)
            VALUES (?, datetime('now'))
            """,
            (user_id,),
        )
        conn.execute(
            "UPDATE xhs_profiles SET posts = ? WHERE user_id = ?",
            (json.dumps(posts, ensure_ascii=False), user_id),
        )


def search_note_details(
    q: str = "", date: str = "", limit: int = 50, offset: int = 0
) -> list[dict]:
    """
    Search note details with optional keyword (title/full_content/author_name)
    and date (YYYY-MM-DD) filter. Returns newest-first.
    """
    _init_history_tables()
    conditions: list[str] = []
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
