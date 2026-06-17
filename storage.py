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
