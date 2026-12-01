from __future__ import annotations

import sqlite3

from persistence.sqlite import SQLiteBackend, _registry
from tests.persistence_sqlite.authority._admission_support import EPOCH, admit, claim, settle
from tests.persistence_sqlite.conftest import store_for

SESSION = "s1"
TRIGGERS = ("session_admissions_settled_stamp", "session_admissions_settled_clear")


def _settled_at(path, admission_id):
    with sqlite3.connect(path) as conn:
        return conn.execute("SELECT settled_at FROM session_admissions WHERE admission_id=?", (admission_id,)).fetchone()[0]


def _columns(path):
    with sqlite3.connect(path) as conn:
        return [row[1] for row in conn.execute("PRAGMA table_info(session_admissions)")]


def _triggers(path):
    with sqlite3.connect(path) as conn:
        return {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='trigger'")}


def _as_the_release_before_the_stamp_left_it(path):
    _registry.close_all()
    with sqlite3.connect(path) as conn:
        for name in TRIGGERS:
            conn.execute(f"DROP TRIGGER {name}")
        conn.execute("ALTER TABLE session_admissions DROP COLUMN settled_at")


def _reopen(scope):
    return SQLiteBackend({scope.hermes_home_key: store_for(scope)}).open(scope)


def test_every_terminal_transition_stamps_the_row_and_leaving_terminal_clears_it(seeded):
    def seed(db, epoch):
        db.create_session(SESSION, source="cli")
        return {name: admit(db, SESSION, name) for name in ("settled", "cancelled", "running", "steered")}

    path, store, rows = seeded(seed)
    assert {_settled_at(path, row["admission_id"]) for row in rows.values()} == {None}
    first = store.admissions.claim(epoch=EPOCH, session_id=SESSION)
    assert first.admission_id == rows["settled"]["admission_id"]
    store.admissions.cancel(epoch=EPOCH, admission_id=rows["cancelled"]["admission_id"])
    assert _settled_at(path, rows["cancelled"]["admission_id"]) is not None
    store.admissions.settle(epoch=EPOCH, admission_id=first.admission_id, generation=first.generation, outcome="completed", result={"answer": 1})
    assert _settled_at(path, first.admission_id) is not None
    running = store.admissions.claim(epoch=EPOCH, session_id=SESSION)
    assert running.admission_id == rows["running"]["admission_id"]
    assert _settled_at(path, running.admission_id) is None
    transfer, _ = store.admissions.steer(epoch=EPOCH, admission_id=rows["steered"]["admission_id"], generation=running.generation)
    assert _settled_at(path, transfer.admission_id) is not None
    assert store.admissions.revert_steer(epoch=EPOCH, admission_id=transfer.admission_id, generation=running.generation)
    assert store.admissions.get(admission_id=transfer.admission_id).status == "queued"
    assert _settled_at(path, transfer.admission_id) is None


def test_a_store_an_older_release_wrote_is_migrated_with_its_rows_unstamped_and_still_pruned_once_stamped(seeded, scope_a):
    def seed(db, epoch):
        db.create_session(SESSION, source="cli")
        row = admit(db, SESSION, "req-1")
        claimed = claim(db, SESSION)
        settle(db, claimed, result={"answer": 42})
        return row

    path, _store, row = seeded(seed)
    assert "settled_at" in _columns(path)
    _as_the_release_before_the_stamp_left_it(path)
    assert "settled_at" not in _columns(path) and not set(TRIGGERS) & _triggers(path)

    store = _reopen(scope_a)
    store.ready()
    assert "settled_at" in _columns(path) and set(TRIGGERS) <= _triggers(path)
    assert _settled_at(path, row["admission_id"]) is None
    assert store.admissions.settled_result(admission_id=row["admission_id"]).result == {"answer": 42}
    first = store.admissions.prune_settled_results(now=4_000_000_000.0)
    assert (first.stamped, first.pruned) == (1, 0)
    assert store.admissions.settled_result(admission_id=row["admission_id"]).result == {"answer": 42}
    assert store.admissions.prune_settled_results(now=4_000_000_000.0).stamped == 0


def test_an_older_release_keeps_reading_and_writing_the_migrated_store(seeded):
    def seed(db, epoch):
        db.create_session(SESSION, source="cli")
        row = admit(db, SESSION, "req-1")
        settle(db, claim(db, SESSION), result={"answer": 42})
        return row

    path, _store, row = seeded(seed)
    _registry.close_all()
    with sqlite3.connect(path) as conn:
        conn.row_factory = sqlite3.Row
        old_columns = ("admission_id", "request_id", "principal_id", "target_session_id", "lineage_json", "payload_json",
                       "payload_digest", "intent", "status", "outcome", "owner_epoch", "generation")
        assert set(old_columns) <= set(conn.execute("SELECT * FROM session_admissions").fetchone().keys())
        conn.execute(f"INSERT INTO session_admissions({','.join(old_columns)}) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                     ("older-writer", "older-writer", "p", SESSION, '["s1"]', "{}", "digest", "queue", "queued", None, EPOCH, None))
        conn.execute("UPDATE session_admissions SET status='terminal', outcome='completed' WHERE admission_id='older-writer'")
        stamped = conn.execute("SELECT settled_at FROM session_admissions WHERE admission_id='older-writer'").fetchone()[0]
        assert stamped is not None
        assert conn.execute("SELECT settled_at FROM session_admissions WHERE admission_id=?", (row["admission_id"],)).fetchone()[0] is not None
