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
