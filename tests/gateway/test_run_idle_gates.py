import pytest

from gateway import run_idle_gates
from hermes_cli.goals import manager as goals
from hermes_cli.heartbeat import HeartbeatState
from persistence_assembly import open_persistence, profile_scope


@pytest.fixture
def store(tmp_path, monkeypatch):
    home = tmp_path / ".hermes"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    db = open_persistence(profile_scope(home=home))
    monkeypatch.setattr(goals, "_DB_CACHE", {str(home): db})
    yield home, db
    db.close()


def _heartbeat(db, status):
    db.state_meta.set("heartbeat:live", HeartbeatState(prompt="p", interval_seconds=60, status=status).to_json())


def test_an_idle_profile_is_not_read_again_until_its_store_is_written(store, monkeypatch):
    home, db = store
    reads = []
    real_probe = run_idle_gates._profile_session_db_probe
    monkeypatch.setattr(run_idle_gates, "_profile_session_db_probe", lambda path: reads.append(path) or real_probe(path))

    assert [run_idle_gates.profile_has_active_heartbeat(home) for _ in range(2)] == [False] * 2
    reads.clear()
    assert [run_idle_gates.profile_has_active_heartbeat(home) for _ in range(5)] == [False] * 5
    assert reads == []

    _heartbeat(db, "active")
    assert run_idle_gates.profile_has_active_heartbeat(home) is True

    _heartbeat(db, "cleared")
    assert [run_idle_gates.profile_has_active_heartbeat(home) for _ in range(2)] == [False] * 2
    reads.clear()
    assert [run_idle_gates.profile_has_active_heartbeat(home) for _ in range(5)] == [False] * 5
    assert reads == []


def test_a_profile_with_work_is_read_every_time(store, monkeypatch):
    home, db = store
    _heartbeat(db, "active")
    reads = []
    real_probe = run_idle_gates._profile_session_db_probe
    monkeypatch.setattr(run_idle_gates, "_profile_session_db_probe", lambda path: reads.append(path) or real_probe(path))

    assert [run_idle_gates.profile_has_active_heartbeat(home) for _ in range(3)] == [True] * 3
    assert len(reads) == 3
