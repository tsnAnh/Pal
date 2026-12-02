import time
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from gateway import delegation_idle_gates as gates
from gateway import run
from gateway.run_auto_resume import tick_profiles
from hermes_state import SessionDB
from persistence.authority.coordination import OwnerStamp
from persistence_assembly import open_persistence, profile_scope


@pytest.fixture
def store(tmp_path):
    handle = open_persistence(profile_scope(home=tmp_path))
    yield handle
    handle.close()


def dispatch(store, delegation_id="d1"):
    store.coordination.record_delegation_dispatch(
        delegation_id=delegation_id, origin_session="k", origin_ui_session_id="", parent_session_id=None,
        dispatched_at=time.time(), owner=OwnerStamp(pid=1, started_at=1), task={})


def test_an_empty_ledger_has_no_sweep_work(tmp_path, store):
    assert gates.profile_has_orphan_sweep_work(tmp_path) is False
    assert gates.profile_has_auto_resume_work(tmp_path) is False


def test_a_running_delegation_is_sweep_work_as_soon_as_it_is_recorded(tmp_path, store):
    assert gates.profile_has_orphan_sweep_work(tmp_path) is False
    assert gates.profile_has_orphan_sweep_work(tmp_path) is False

    dispatch(store)

    assert gates.profile_has_orphan_sweep_work(tmp_path) is True


def test_a_home_without_a_store_has_no_sweep_work(tmp_path):
    assert gates.profile_has_orphan_sweep_work(tmp_path / "absent") is False
    assert gates.profile_has_auto_resume_work(tmp_path / "absent") is False


def test_the_auto_resume_pass_does_not_enter_a_profile_with_nothing_to_resume(tmp_path, store, monkeypatch):
    entered = []

    @contextmanager
    def scope(home, *args, **kwargs):
        entered.append(home)
        yield

    monkeypatch.setattr(run, "_profile_runtime_scope", scope)
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    runner = SimpleNamespace(_served_profile_homes={"default": tmp_path}, _primary_profile_name="default")

    assert [tick_profiles(runner) for _ in range(3)] == [[], [], []]
    assert entered == []


def test_an_idle_auto_resume_pass_resolves_no_store_location(tmp_path, monkeypatch):
    import persistence_assembly

    SessionDB(db_path=tmp_path / "state.db").close()

    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    runner = SimpleNamespace(_served_profile_homes={"default": tmp_path}, _primary_profile_name="default")
    assert [tick_profiles(runner) for _ in range(3)] == [[]] * 3
    resolved = []
    real_scope = persistence_assembly.profile_scope
    monkeypatch.setattr(persistence_assembly, "profile_scope", lambda **kwargs: resolved.append(kwargs) or real_scope(**kwargs))

    assert tick_profiles(runner) == []
    assert resolved == []
