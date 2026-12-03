from __future__ import annotations

import sqlite3
from pathlib import Path

BOT_CHAT_TITLE = "Bot Chat"
_LOCAL_PREFIX = "local-"


def _read(home, sql: str, args: tuple):
    path = Path(home).resolve() / "state.db"
    if not path.is_file():
        return None
    from hermes_cli.sqlite_util import open_db
    conn = open_db(path, db_label="state.db (initiative chat)", busy_timeout_ms=10_000)
    try:
        return conn.execute(sql, args).fetchone()
    except sqlite3.OperationalError:
        return None
    finally:
        conn.close()


def bot_chat_id(home) -> str | None:
    row = _read(home, "SELECT chat_id FROM sessions WHERE title = ? AND chat_id LIKE ? "
                      "ORDER BY started_at DESC LIMIT 1", (BOT_CHAT_TITLE, _LOCAL_PREFIX + "%"))
    return row["chat_id"] if row is not None else None


def owner_replied_between(home, chat_id: str, start: float, end: float) -> bool:
    row = _read(home, "SELECT 1 FROM messages m JOIN sessions s ON s.id = m.session_id "
                      "WHERE s.chat_id = ? AND m.role = 'user' AND m.display_kind IS NULL "
                      "AND m.timestamp > ? AND m.timestamp <= ? LIMIT 1", (chat_id, start, end))
    return row is not None
