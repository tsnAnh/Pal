"""A ledger created before ``Actor.AUTO`` refuses 'auto' in abandoned_by. Opening it rebuilds the table once,
losslessly, and automatic expiry then writes without a database error."""

import json
import logging
import sqlite3

import pytest

from gateway import commitments as cm
from gateway import commitments_capture as capture
from gateway.commitments import Actor, Route, State

NOW = 1_800_000_000.0
ROUTE = Route(platform="telegram", chat_id="42", thread_id=None, chat_type="dm", session_key="agent:main:telegram:dm:42",
              session_id="s1")
LEGACY_CHECK = "abandoned_by IN ('bot', 'owner')"
ROWS = ((5, "cm_bot", "abandoned", "bot"), (9, "cm_owner", "abandoned", "owner"), (12, "cm_open", "open", None))


def _insert(conn, rowid, commitment_id, state, abandoned_by, *, subject=None):
    conn.execute(
        "INSERT INTO commitments (rowid, id, profile, promise, owner_requested, state, rev, created_at, updated_at, route_json, "
        "abandoned_by) VALUES (?, ?, 'main', ?, 1, ?, 1, ?, ?, '{}', ?)",
        (rowid, commitment_id, f"promise {commitment_id}", state, NOW, NOW, abandoned_by))
    conn.execute("INSERT INTO commitment_events (event_key, commitment_id, to_state, rev, actor, at, detail_json) "
                 "VALUES (?, ?, 'open', 1, 'bot', ?, ?)",
                 (f"k-{commitment_id}", commitment_id, NOW, json.dumps({"subject": subject} if subject else {})))


@pytest.fixture
def legacy(tmp_path):
    conn = sqlite3.connect(tmp_path / "state.db")
    conn.executescript(cm._DDL.replace(cm._names(Actor), "'bot', 'owner'"))
    conn.executescript(
        "CREATE INDEX idx_legacy_state ON commitments (state, created_at);"
        "CREATE VIEW open_commitments AS SELECT id FROM commitments WHERE state = 'open';"
        "CREATE TRIGGER commitments_touch AFTER UPDATE ON commitments BEGIN SELECT 1; END;")
    for row in ROWS:
        _insert(conn, *row)
    conn.commit()
    assert LEGACY_CHECK in _schema(conn, "commitments")
    conn.close()
    return tmp_path


def _schema(conn, name):
    return conn.execute("SELECT sql FROM sqlite_master WHERE name = ?", (name,)).fetchone()[0]


def _snapshot(home):
    conn = sqlite3.connect(home / "state.db")
    try:
        return {
            "rows": conn.execute("SELECT rowid, * FROM commitments ORDER BY rowid").fetchall(),
            "columns": [r[1:] for r in conn.execute("PRAGMA table_info(commitments)")],
            "objects": conn.execute("SELECT type, name, sql FROM sqlite_master WHERE name NOT IN ('commitments', 'commitment_events') "
                                    "AND name NOT LIKE 'sqlite_autoindex%' ORDER BY name").fetchall(),
            "events": conn.execute("SELECT * FROM commitment_events ORDER BY seq").fetchall(),
            "table": _schema(conn, "commitments"),
            "version": conn.execute("PRAGMA schema_version").fetchone()[0],
        }
    finally:
        conn.close()


def test_opening_a_legacy_ledger_widens_the_check_and_keeps_everything(legacy):
    before = _snapshot(legacy)
    cm.get(legacy, "cm_open")
    after = _snapshot(legacy)
    assert "'auto'" in after["table"] and LEGACY_CHECK not in after["table"]
    assert (after["rows"], after["columns"], after["objects"], after["events"]) == \
           (before["rows"], before["columns"], before["objects"], before["events"])
    assert {name for _, name, _ in after["objects"]} >= {"idx_legacy_state", "idx_commitments_active", "open_commitments",
                                                         "commitments_touch"}
    conn = sqlite3.connect(legacy / "state.db")
    try:
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        assert conn.execute("SELECT id, abandoned_by FROM commitments ORDER BY rowid").fetchall() == \
               [("cm_bot", "bot"), ("cm_owner", "owner"), ("cm_open", None)]
        assert conn.execute("SELECT id FROM open_commitments").fetchall() == [("cm_open",)]
    finally:
        conn.close()


def test_the_rebuild_keeps_each_rowid(legacy):
    cm.get(legacy, "cm_open")
    conn = sqlite3.connect(legacy / "state.db")
    try:
        assert conn.execute("SELECT rowid, id FROM commitments ORDER BY rowid").fetchall() == \
               [(5, "cm_bot"), (9, "cm_owner"), (12, "cm_open")]
    finally:
        conn.close()


def test_a_second_open_changes_nothing(legacy):
    cm.get(legacy, "cm_open")
    first = _snapshot(legacy)
    cm.get(legacy, "cm_open")
    assert _snapshot(legacy) == first


def test_automatic_expiry_writes_auto_after_the_migration(legacy):
    conn = sqlite3.connect(legacy / "state.db")
    _insert(conn, 20, "cm_msg", "open", None, subject="message:proc_1")
    conn.execute("UPDATE commitments SET created_at = ? WHERE id = 'cm_msg'", (NOW,))
    conn.commit()
    conn.close()
    assert capture.settle_stale_messages(legacy, NOW + capture.MESSAGE_PROMISE_TTL_SECONDS) == 1
    closed = cm.get(legacy, "cm_msg")
    assert (closed.state, closed.abandoned_by) == (State.ABANDONED, Actor.AUTO)


def test_a_fresh_ledger_already_allows_auto(tmp_path):
    cm.promise(tmp_path, event_key="k", profile="main", text="Ship it", owner_requested=True, due_at=None, route=ROUTE,
               now=NOW)
    conn = sqlite3.connect(tmp_path / "state.db")
    try:
        assert "'auto'" in _schema(conn, "commitments")
    finally:
        conn.close()
    before = _snapshot(tmp_path)
    cm.list_active(tmp_path)
    assert _snapshot(tmp_path) == before


def test_a_failed_copy_rolls_back_logs_once_and_leaves_the_legacy_table(legacy, caplog):
    conn = sqlite3.connect(legacy / "state.db")
    conn.execute("PRAGMA ignore_check_constraints = ON")
    conn.execute("UPDATE commitments SET abandoned_by = 'ghost' WHERE id = 'cm_bot'")
    conn.commit()
    conn.close()
    before = _snapshot(legacy)
    with caplog.at_level(logging.ERROR, logger="gateway.commitments"):
        assert cm.get(legacy, "cm_open").state is State.OPEN
    after = _snapshot(legacy)
    assert after["table"] == before["table"] and LEGACY_CHECK in after["table"]
    assert (after["rows"], after["objects"]) == (before["rows"], before["objects"])
    assert [r.levelno for r in caplog.records] == [logging.ERROR]
    conn = sqlite3.connect(legacy / "state.db")
    try:
        assert conn.execute("SELECT name FROM sqlite_master WHERE name = 'commitments_rebuilt'").fetchall() == []
    finally:
        conn.close()
