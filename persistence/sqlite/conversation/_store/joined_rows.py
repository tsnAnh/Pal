"""One-time repair of user rows an earlier build joined a machine message into.

That join was stored as one row: a bot's message, a notice or a cron marker lost its own row, and the reply to it read as written to the owner. The originals are still in the store. Each becomes compacted history again (shown, never re-sent) and the joined row becomes ``model_only`` (sent, never shown), so the model reads the same bytes as before and nothing is deleted. History orders a message by its first shown row, so every earlier row a compaction superseded with an identical copy is shown again too, except older copies of a joined row, which stay hidden; otherwise the restored rows would sort above the turns copied after them. A join whose originals do not add up to it is left as stored.
"""

from __future__ import annotations

import logging
from typing import Any, Optional

from persistence.sqlite.conversation._store.display_reconcile import reconcile_display_orders
from persistence.sqlite.conversation._store.identity import _uid_list
from persistence.sqlite.conversation._store.messages import _decode_content
from session_rules.turns import MODEL_ONLY_DISPLAY_METADATA_KEY, STEER_DISPLAY_KIND, TODO_INJECTION_HEADER

logger = logging.getLogger("hermes_state")

JOINED_ROWS_REPAIR_DONE = "joined_user_rows_repair_3"

_JOINED_SQL = (
    "SELECT id, session_id, content, message_uid, absorbed_message_uids FROM messages WHERE role = 'user'"
    " AND (active = 1 OR compacted = 1) AND message_uid IS NOT NULL AND absorbed_message_uids IS NOT NULL")
_COPIES_SQL = (
    "SELECT id, content, display_kind, active, compacted, absorbed_message_uids FROM messages"
    " WHERE session_id = ? AND message_uid = ? AND role = 'user' AND id <> ? ORDER BY id DESC")
_UNDO_SUPERSEDING_SQL = (
    "UPDATE messages SET compacted = 1 WHERE session_id = :session AND id < :joined AND active = 0 AND compacted = 0"
    " AND absorbed_message_uids IS NULL"
    " AND (message_uid, role, COALESCE(content, '')) IN (SELECT message_uid, role, COALESCE(content, '') FROM messages"
    " WHERE session_id = :session AND (active = 1 OR compacted = 1))")


def _original(conn, session_id: str, uid: str, joined_id: int) -> Optional[Any]:
    """The shown copy of *uid*'s own row, else its newest removed one; None when only joins hold it."""
    copies = [row for row in conn.execute(_COPIES_SQL, (session_id, uid, joined_id)).fetchall()
              if not _uid_list(row["absorbed_message_uids"])]
    return next((row for row in copies if row["active"] or row["compacted"]), copies[0] if copies else None)


def _split(conn, joined) -> bool:
    session_id, joined_id = joined["session_id"], joined["id"]
    found = [_original(conn, session_id, uid, joined_id)
             for uid in (joined["message_uid"], *_uid_list(joined["absorbed_message_uids"]))]
    originals = [row for row in found if row is not None]
    if len(originals) < 2 or not any(
            row["display_kind"] not in (None, "", STEER_DISPLAY_KIND) for row in originals):
        return False
    content = _decode_content(joined["content"])
    texts = [_decode_content(row["content"]) for row in originals]
    if not isinstance(content, str) or not all(isinstance(text, str) for text in texts):
        return False
    whole = "\n\n".join(text for text in texts if text)
    rest = content[len(whole):].lstrip()
    if not content.startswith(whole) or (rest and not rest.startswith(TODO_INJECTION_HEADER)):
        return False
    conn.executemany("UPDATE messages SET compacted = 1 WHERE id = ?",
                     [(row["id"],) for row in originals if not row["active"] and not row["compacted"]])
    conn.execute(
        "UPDATE messages SET display_metadata = json_set(COALESCE(display_metadata, '{}'), ?, json('true'))"
        " WHERE id = ?", (f"$.{MODEL_ONLY_DISPLAY_METADATA_KEY}", joined_id))
    conn.execute(_UNDO_SUPERSEDING_SQL, {"session": session_id, "joined": joined_id})
    return True


def repair_joined_user_rows(holder, conn) -> int:
    """Run the one-time repair on the writer connection ``conn`` (autocommit, no open transaction)."""
    if conn.execute("SELECT 1 FROM state_meta WHERE key = ?", (JOINED_ROWS_REPAIR_DONE,)).fetchone():
        return 0
    joined = conn.execute(_JOINED_SQL).fetchall()
    conn.execute("BEGIN IMMEDIATE")
    try:
        split = [row for row in joined if _split(conn, row)]
        for session_id in {row["session_id"] for row in split}:
            reconcile_display_orders(holder, conn, session_id)
        conn.execute("INSERT OR IGNORE INTO state_meta (key, value) VALUES (?, '1')", (JOINED_ROWS_REPAIR_DONE,))
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    if split:
        logger.info("Joined user rows: restored the originals of %d row(s)", len(split))
    return len(split)


def advance_joined_rows_repair(holder, conn) -> None:
    """Open-time entry point: a repair that cannot run now must never fail the open."""
    try:
        repair_joined_user_rows(holder, conn)
    except Exception:  # health: allow BLE001 -- a one-time repair must never fail opening state.db
        logger.warning("Joined user row repair skipped this open; it retries on the next one", exc_info=True)


__all__ = ["JOINED_ROWS_REPAIR_DONE", "advance_joined_rows_repair", "repair_joined_user_rows"]
