from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
import threading
from types import SimpleNamespace

import pytest

from tests.waiting import wait_until
from tui_gateway import change_watch_loop, server, served_homes
from utils.file_events import FileEventHub

QUIET_S = 0.6

WRITE_SESSION = (
    "import sqlite3, sys\n"
    "conn = sqlite3.connect(sys.argv[1])\n"
    "conn.execute(\"UPDATE sessions SET title = 'renamed' WHERE id = 's1'\")\n"
    "conn.commit()\n")
INSTALL_SKILL = (
    "import pathlib, sys\n"
    "skill = pathlib.Path(sys.argv[1])\n"
    "skill.mkdir(parents=True)\n"
    "(skill / 'SKILL.md').write_text('---\\nname: demo\\ndescription: demo\\n---\\n')\n")


class _Client:
    def write(self, frame):
        pass


def _seed_store(db_path):
    conn = sqlite3.connect(db_path)
    conn.executescript(
        "CREATE TABLE sessions (id TEXT PRIMARY KEY, title TEXT, started_at REAL, "
        "message_count INTEGER, last_activity_at REAL, last_activity_description TEXT);"
        "INSERT INTO sessions VALUES ('s1', 'hello', 1, 3, 1, NULL);")
    conn.commit()
    conn.close()
    aged = os.stat(db_path).st_mtime_ns - 60 * 1_000_000_000
    os.utime(db_path, ns=(aged, aged))


def _another_process(code, *args):
    subprocess.run([sys.executable, "-c", code, *map(str, args)], check=True, timeout=60)


def _quiet(passes):
    seen = -1
    while seen != len(passes):
        seen = len(passes)
        threading.Event().wait(QUIET_S)  # health: allow HX013 -- the quiet period is the behaviour under test


def _prepared(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / "skills" / "devops").mkdir(parents=True)
    (home / "config.yaml").write_text("display: {}\n")
    _seed_store(home / "state.db")
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setattr(server, "_hermes_home", str(home))
    monkeypatch.setattr(server, "_cfg_cache", None)
    for name in ("_change_sigs", "_change_checked_at", "_change_broadcast_at", "_sessions_db_sig_cache",
                 "_bot_threads_sig_cache", "_resolve_memo", "_CHANGE_BROADCAST_FLOOR_S", "_IDLE_BACKOFF_MAX_S"):
        monkeypatch.setattr(server, name, {})
    monkeypatch.setattr(server, "_homes_view_cache", None, raising=False)
    monkeypatch.setattr(server, "_live_transports", {_Client()})
    monkeypatch.setattr(server, "_served_profile_homes", set())
    monkeypatch.setattr(served_homes, "_homes", {})
    events: list[str] = []
    monkeypatch.setattr(server, "_broadcast_global_event", lambda event, payload=None, **_k: events.append(event))
    passes: list[bool] = []
    real_pass = server._run_watch_pass

    def counting_pass(due=None, event_driven=False):
        passes.append(event_driven)
        return real_pass(due, event_driven)

    return SimpleNamespace(home=home, events=events, passes=passes, tmp_path=tmp_path, run_pass=counting_pass)


def _started(env, hub, monkeypatch, *, settles=True):
    loop = change_watch_loop.WatchLoop(env.run_pass, hub=hub, poll_s=0.05)
    monkeypatch.setattr(change_watch_loop, "_current", loop)
    threading.Thread(target=loop.run, daemon=True).start()
    wait_until(lambda: "sessions.changed" in server._change_sigs, what="the first pass to seed the signatures")
    if settles:
        _quiet(env.passes)
    env.events.clear()
    return loop


@pytest.fixture()
def live(tmp_path, monkeypatch):
    env = _prepared(tmp_path, monkeypatch)
    hub = FileEventHub(step_ms=20, debounce_ms=40, resync_s=3600.0)
    loop = _started(env, hub, monkeypatch)
    yield env
    loop.close()
    hub.close()


def test_an_idle_gateway_runs_no_watch_pass(live):
    before = len(live.passes)
    assert not threading.Event().wait(1.5)  # health: allow HX013 -- an idle gateway running no pass is an absence over time
    assert len(live.passes) == before


def test_a_session_written_by_another_process_is_announced(live):
    _another_process(WRITE_SESSION, live.home / "state.db")
    wait_until(lambda: "sessions.changed" in live.events, what="sessions.changed")


def test_a_skill_installed_by_another_process_is_announced(live):
    _another_process(INSTALL_SKILL, live.home / "skills" / "devops" / "demo")
    wait_until(lambda: "skills.changed" in live.events, what="skills.changed")


def test_a_profile_served_later_is_watched(live):
    other = live.tmp_path / "other"
    other.mkdir()
    _seed_store(other / "state.db")
    before = len(live.passes)
    served_homes.replace({"other": other})
    wait_until(lambda: len(live.passes) > before, what="a pass for the new profile")
    _quiet(live.passes)
    live.events.clear()
    _another_process(WRITE_SESSION, other / "state.db")
    wait_until(lambda: "sessions.changed" in live.events, what="sessions.changed for the new profile")


def test_a_pass_for_a_move_the_broadcast_floor_held_back_still_happens(live, monkeypatch):
    monkeypatch.setattr(server, "_CHANGE_BROADCAST_FLOOR_S", {"sessions.changed": 1.5})
    _another_process(WRITE_SESSION, live.home / "state.db")
    wait_until(lambda: "sessions.changed" in live.events, what="the first broadcast")
    live.events.clear()
    conn = sqlite3.connect(live.home / "state.db")
    conn.execute("UPDATE sessions SET title = 'again' WHERE id = 's1'")
    conn.commit()
    conn.close()
    wait_until(lambda: "sessions.changed" in live.events, what="the trailing broadcast")


def test_without_the_os_watcher_a_write_is_still_announced(tmp_path, monkeypatch):
    env = _prepared(tmp_path, monkeypatch)
    monkeypatch.setitem(sys.modules, "watchfiles._rust_notify", None)
    hub = FileEventHub(step_ms=20, debounce_ms=40)
    loop = _started(env, hub, monkeypatch, settles=False)
    _another_process(WRITE_SESSION, env.home / "state.db")
    wait_until(lambda: "sessions.changed" in env.events, what="sessions.changed through polling")
    loop.close()
    hub.close()
