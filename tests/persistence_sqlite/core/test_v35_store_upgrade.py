"""A version-35 store of the release before the turn clock, opened by this one: both releases' schema objects are
there, its rows are kept, a large history is indexed after the open, and the older release can still write to it.

``tests/fixtures/state_db_v35_settled_at.sql`` is the DDL that release's own open leaves behind."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from persistence.sqlite._schema_ddl import SCHEMA_VERSION
from persistence_assembly import open_persistence, profile_scope
from tests.persistence_sqlite.conftest import profile_home

_OLD_DDL = Path(__file__).parents[2] / "fixtures" / "state_db_v35_settled_at.sql"
_SESSION = "s1"
_OLD_TRIGGERS = {"session_admissions_settled_stamp", "session_admissions_settled_clear"}
_NEW_COLUMNS = {("sessions", "turn_started_at"), ("session_admissions", "started_at"), ("session_admissions", "transcript_mark")}
_NEW_AT_OPEN = {
    "tool_attempts", "sessions_turn_clock_end", "idx_session_admissions_open", "idx_session_admissions_steering",
    "idx_session_admissions_request", "idx_worker_executions_open"}
_AFTER_OPEN = {
    "idx_messages_session_any_uid", "message_rare_rows", "messages_rare_rows_insert", "messages_rare_rows_update",
    "message_reply_holds", "messages_reply_holds_insert", "messages_reply_holds_update",
    "messages_reply_holds_release"}


def _admit(conn, name, status, settled_at=None):
    conn.execute(
        "INSERT INTO session_admissions(admission_id, request_id, principal_id, target_session_id, lineage_json, "
        "payload_json, payload_digest, intent, status, outcome, settled_at) VALUES (?, ?, 'p', ?, '[\"s1\"]', "
        "'{\"text\": \"hi\"}', 'digest', 'queue', ?, ?, ?)",
        (name, name, _SESSION, status, "completed" if status == "terminal" else None, settled_at))


@pytest.fixture
def old_store():
    path = profile_home("old") / "state.db"
    with closing(sqlite3.connect(path)) as conn:
        conn.executescript(_OLD_DDL.read_text(encoding="utf-8"))
        conn.execute("INSERT INTO schema_version(version) VALUES (35)")
        conn.executemany("INSERT INTO state_meta(key, value) VALUES (?, '1')", [
            ("message_uid_backfill",), ("legacy_refusal_repair",), ("joined_user_rows_repair_3",)])
        conn.execute("INSERT INTO sessions(id, source, started_at) VALUES (?, 'cli', 1.0)", (_SESSION,))
        conn.execute("INSERT INTO messages(session_id, role, content, timestamp, message_uid) "
                     "VALUES (?, 'user', 'kept words', 2.0, 'uid-1')", (_SESSION,))
        _admit(conn, "done", "terminal", 1234.0)
        _admit(conn, "waiting", "queued")
        conn.commit()
    return path


def _objects(path):
    with closing(sqlite3.connect(path)) as conn:
        return dict(conn.execute("SELECT name, sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'"))


def _columns(path):
    with closing(sqlite3.connect(path)) as conn:
        return {(table, row[1]): row for (table,) in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE '%_fts%'").fetchall()
            for row in conn.execute(f'PRAGMA table_info("{table}")')}


def _admission(path, name):
    with closing(sqlite3.connect(path)) as conn:
        return conn.execute("SELECT status, started_at, settled_at FROM session_admissions WHERE admission_id = ?",
                            (name,)).fetchone()


def _open(path):
    return open_persistence(profile_scope(home=path.parent), eager=True)


def test_an_older_release_store_gets_both_schemas_keeps_its_rows_and_reopens_unchanged(old_store):
    before, fresh = _columns(old_store), profile_home("fresh") / "state.db"
    with _open(fresh), _open(old_store):
        pass
    added, wanted = _columns(old_store), _objects(fresh)
    assert _NEW_COLUMNS <= set(added) - set(before) and set(_columns(fresh)) - set(added) <= {
        key for key in _columns(fresh) if key[0] in _AFTER_OPEN}
    for key in set(added) - set(before):
        if key[0] in {table for table, _column in before}:
            _cid, name, _type, notnull, default, _pk = added[key]
            assert not notnull or default is not None, f"the older release cannot insert into {key[0]} without {name}"

    opened = _objects(old_store)
    assert _OLD_TRIGGERS | _NEW_AT_OPEN <= set(opened)
    assert set(wanted) - set(opened) == _AFTER_OPEN, "history is indexed after readiness, never by the open"
    assert _admission(old_store, "done") == ("terminal", None, 1234.0)
    assert _admission(old_store, "waiting") == ("queued", None, None)

    with _open(old_store) as store:
        store.search.retry_deferred_search_recovery()
    indexed = _objects(old_store)
    assert set(indexed) == set(wanted)
    assert {name: sql for name, sql in indexed.items() if "TRIGGER" in (sql or "")} == {
        name: sql for name, sql in wanted.items() if "TRIGGER" in (sql or "")}

    with closing(sqlite3.connect(old_store)) as conn:
        assert conn.execute("SELECT content, message_uid FROM messages").fetchall() == [("kept words", "uid-1")]
        cookie = conn.execute("PRAGMA schema_version").fetchone()
        with _open(old_store):
            pass
        assert conn.execute("PRAGMA schema_version").fetchone() == cookie
        assert conn.execute("SELECT version FROM schema_version").fetchall() == [(SCHEMA_VERSION,)]


def test_the_turn_clock_and_the_settle_stamp_do_not_undo_each_other_on_an_upgraded_store(old_store):
    with _open(old_store) as store:
        epoch = store.runtime.begin_epoch(instance_id="owner")
        claimed = store.admissions.claim(epoch=epoch, session_id=_SESSION)
        status, started, settled = _admission(old_store, "waiting")
        assert (status, settled) == ("started", None) and started is not None
        assert store.sessions.get(_SESSION).turn_started_at == started
        store.admissions.settle(epoch=epoch, admission_id="waiting", generation=claimed.generation, outcome="completed")
        status, kept, settled = _admission(old_store, "waiting")
        assert (status, kept) == ("terminal", started) and settled is not None
        assert store.sessions.get(_SESSION).turn_started_at is None
    assert _admission(old_store, "done")[2] == 1234.0
