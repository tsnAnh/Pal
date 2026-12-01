import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

import persistence_assembly
from tools import bot_thread_ledger
from tui_gateway import server

PASSES = 20


class _Client:
    def write(self, frame):
        pass


def _seed_store(db_path):
    conn = sqlite3.connect(db_path)
    conn.executescript(
        "CREATE TABLE sessions (id TEXT PRIMARY KEY, title TEXT, started_at REAL, "
        "message_count INTEGER, last_activity_at REAL, last_activity_description TEXT);"
        "INSERT INTO sessions VALUES ('s1', 'hello', 1, 3, 1, NULL);"
    )
    conn.commit()
    conn.close()


def _age(path, seconds=60):
    aged = os.stat(path).st_mtime_ns - seconds * 1_000_000_000
    os.utime(path, ns=(aged, aged))


@pytest.fixture()
def watched(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    (home / "config.yaml").write_text("display: {}\n")
    monkeypatch.setattr(server, "_hermes_home", str(home))
    monkeypatch.setattr(server, "_cfg_cache", None)
    for name in ("_change_sigs", "_change_checked_at", "_change_broadcast_at", "_sessions_db_sig_cache",
                 "_bot_threads_sig_cache", "_resolve_memo"):
        monkeypatch.setattr(server, name, {})
    monkeypatch.setattr(server, "_homes_view_cache", None, raising=False)
    monkeypatch.setattr(server, "_live_transports", set())
    monkeypatch.setattr(server, "_served_profile_homes", set())
    events = []
    monkeypatch.setattr(server, "_broadcast_global_event", lambda ev, payload=None, **_k: events.append(ev))
    return home, events


def _pass():
    server._change_checked_at.clear()
    server._run_watch_pass()


def test_a_store_with_no_bot_threads_is_not_reopened_every_pass(watched, monkeypatch):
    home, _events = watched
    db = home / "state.db"
    _seed_store(db)
    reads = []
    real_revision = bot_thread_ledger.revision_readonly
    monkeypatch.setattr(bot_thread_ledger, "revision_readonly", lambda path: reads.append(path) or real_revision(path))
    server._bot_threads_sig()
    _age(db)
    server._bot_threads_sig()
    reads.clear()

    for _ in range(PASSES):
        server._bot_threads_sig()

    assert reads == []


def test_idle_passes_do_not_resolve_the_served_profiles_again(watched, tmp_path, monkeypatch):
    served = [tmp_path / "profiles" / f"p{index}" for index in range(6)]
    for profile in served:
        profile.mkdir(parents=True)
        _seed_store(profile / "state.db")
        _age(profile / "state.db")
    monkeypatch.setattr(server, "_served_profile_homes", set(served))
    resolved = []
    real_resolve = Path.resolve

    def spy(self, *args, **kwargs):
        if self.is_relative_to(tmp_path / "profiles"):
            resolved.append(self)
        return real_resolve(self, *args, **kwargs)

    monkeypatch.setattr(Path, "resolve", spy)
    server._broadcast_watched_changes(now=0.0)
    after_first = len(resolved)
    assert after_first >= len(served)

    for tick in range(1, PASSES):
        server._broadcast_watched_changes(now=tick * 10.0)

    assert len(resolved) == after_first


def test_nobody_connected_reads_no_store_and_the_next_client_hears_what_moved(watched, monkeypatch):
    home, events = watched
    db = home / "state.db"
    _seed_store(db)
    _age(db)
    _pass()
    events.clear()
    reads = []
    real_reader = persistence_assembly.open_persistence_reader
    monkeypatch.setattr(persistence_assembly, "open_persistence_reader",
                        lambda *a, **k: reads.append(a) or real_reader(*a, **k))

    conn = sqlite3.connect(db)
    conn.execute("UPDATE sessions SET title = 'renamed' WHERE id = 's1'")
    conn.commit()
    conn.close()
    for _ in range(PASSES):
        _pass()
    assert (reads, events) == ([], [])

    client = _Client()
    server.register_live_transport(client)
    try:
        _pass()
    finally:
        server.unregister_live_transport(client)
    assert "sessions.changed" in events


def test_a_session_written_by_another_process_reaches_a_connected_client(watched):
    home, events = watched
    db = home / "state.db"
    _seed_store(db)
    _age(db)
    client = _Client()
    server.register_live_transport(client)
    try:
        _pass()
        assert "sessions.changed" not in events

        subprocess.run(
            [sys.executable, "-c",
             "import sqlite3, sys; c = sqlite3.connect(sys.argv[1]); "
             "c.execute(\"INSERT INTO sessions VALUES ('s2', 'from cli', 2, 0, 2, NULL)\"); c.commit()", str(db)],
            check=True)
        _pass()
    finally:
        server.unregister_live_transport(client)

    assert events.count("sessions.changed") == 1


def test_a_pass_lists_the_served_homes_once_however_many_signatures_read_them(watched, tmp_path, monkeypatch):
    served = [tmp_path / "profiles" / f"p{index}" for index in range(4)]
    for profile in served:
        profile.mkdir(parents=True)
        _seed_store(profile / "state.db")
    monkeypatch.setattr(server, "_served_profile_homes", set(served))
    listings = []
    real_listing = server._served_sibling_homes
    monkeypatch.setattr(server, "_served_sibling_homes", lambda: listings.append(1) or real_listing())
    client = _Client()
    server.register_live_transport(client)
    try:
        _pass()
        listings.clear()
        for _ in range(PASSES):
            _pass()
    finally:
        server.unregister_live_transport(client)

    assert len(listings) == PASSES


def test_a_profile_served_between_passes_is_watched_from_the_next_pass(watched, tmp_path):
    _home, events = watched
    newcomer = tmp_path / "profiles" / "newcomer"
    newcomer.mkdir(parents=True)
    _seed_store(newcomer / "state.db")
    _age(newcomer / "state.db")
    client = _Client()
    server.register_live_transport(client)
    try:
        _pass()
        server._served_profile_homes.add(newcomer)
        server._change_broadcast_at.clear()
        _pass()
        events.clear()
        server._change_broadcast_at.clear()

        conn = sqlite3.connect(newcomer / "state.db")
        conn.execute("UPDATE sessions SET title = 'renamed' WHERE id = 's1'")
        conn.commit()
        conn.close()
        _pass()
    finally:
        server.unregister_live_transport(client)

    assert "sessions.changed" in events


def test_room_drivers_are_looked_up_only_when_a_room_log_moved(watched, tmp_path, monkeypatch):
    from types import SimpleNamespace

    from tui_gateway import hosted_room_service

    store = tmp_path / "rooms" / "state.db"
    woken, listings = [], []
    service = SimpleNamespace(db_path=store, wakeup=lambda: woken.append(store))
    other = SimpleNamespace(db_path=tmp_path / "elsewhere" / "state.db", wakeup=lambda: woken.append("other"))
    monkeypatch.setattr(hosted_room_service, "live_room_services", lambda: listings.append(1) or [service, other])
    monkeypatch.setattr(server, "_groups_woken_heads", {})
    monkeypatch.setattr(server, "_realpath_of", lambda path: Path(path))

    def log_at(seq):
        server._room_store_sig_cache[str(store)] = (0, {"room": SimpleNamespace(next_seq=seq)}, False)

    log_at(1)
    server._wake_room_drivers()
    listings.clear()
    woken.clear()

    for _ in range(PASSES):
        server._wake_room_drivers()
    assert (listings, woken) == ([], [])

    log_at(2)
    server._wake_room_drivers()
    assert woken == [store]
