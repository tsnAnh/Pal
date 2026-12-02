from __future__ import annotations

import sys
import threading

import pytest

from tests.waiting import wait_until
from utils.file_events import FileEventHub

QUIET_S = 0.6


@pytest.fixture()
def hub():
    watcher = FileEventHub(step_ms=20, debounce_ms=40, resync_s=3600.0, retry_s=0.2)
    yield watcher
    watcher.close()


def _settle(sub):
    wait_until(lambda: sub.live, what="the OS watcher to start")
    while sub.event.wait(QUIET_S):
        sub.event.clear()


def test_a_write_in_a_watched_directory_wakes_the_subscriber(hub, tmp_path):
    sub = hub.subscribe()
    sub.watch([str(tmp_path / "state.db")])
    _settle(sub)
    (tmp_path / "state.db").write_bytes(b"x")
    assert sub.event.wait(5.0)


def test_a_write_in_another_directory_does_not_wake_the_subscriber(hub, tmp_path):
    watched, other = tmp_path / "watched", tmp_path / "other"
    watched.mkdir()
    other.mkdir()
    sub = hub.subscribe()
    sub.watch([str(watched / "state.db")])
    _settle(sub)
    (other / "state.db").write_bytes(b"x")
    assert not sub.event.wait(QUIET_S)
    (watched / "state.db").write_bytes(b"x")
    assert sub.event.wait(5.0)


def test_an_idle_subscriber_is_never_woken(hub, tmp_path):
    woken = []
    sub = hub.subscribe(on_wake=lambda: woken.append(1))
    sub.watch([str(tmp_path / "state.db")])
    _settle(sub)
    woken.clear()
    assert not sub.event.wait(QUIET_S)
    assert woken == []


def test_a_directory_created_after_subscribing_is_watched_once_the_subscriber_asks_again(hub, tmp_path):
    target = tmp_path / "late" / "state.db"
    sub = hub.subscribe()
    sub.watch([str(target)])
    _settle(sub)
    target.parent.mkdir()
    assert sub.event.wait(5.0)
    sub.event.clear()
    sub.watch([str(target)])
    _settle(sub)
    target.write_bytes(b"x")
    assert sub.event.wait(5.0)


def test_paths_added_later_are_watched(hub, tmp_path):
    first, second = tmp_path / "first", tmp_path / "second"
    first.mkdir()
    second.mkdir()
    sub = hub.subscribe()
    sub.watch([str(first / "state.db")])
    _settle(sub)
    sub.watch([str(first / "state.db"), str(second / "state.db")])
    _settle(sub)
    (second / "state.db").write_bytes(b"x")
    assert sub.event.wait(5.0)


def test_a_closed_subscription_is_not_woken(hub, tmp_path):
    kept, dropped = hub.subscribe(), hub.subscribe()
    for sub in (kept, dropped):
        sub.watch([str(tmp_path / "state.db")])
    _settle(kept)
    dropped.event.clear()
    dropped.close()
    (tmp_path / "state.db").write_bytes(b"x")
    assert kept.event.wait(5.0)
    assert not dropped.event.is_set()


def test_a_missing_watcher_library_leaves_the_subscription_not_live(monkeypatch, tmp_path):
    monkeypatch.setitem(sys.modules, "watchfiles._rust_notify", None)
    watcher = FileEventHub(step_ms=20, debounce_ms=40)
    sub = watcher.subscribe()
    sub.watch([str(tmp_path / "state.db")])
    assert not threading.Event().wait(0.3)  # health: allow HX013 -- no event can arrive: the absence is the behaviour under test
    assert not sub.live
    watcher.close()


def test_a_wait_ends_on_a_write_and_on_stop_without_a_timer(hub, tmp_path):
    from utils.wakeable_event import WakeableEvent

    sub = hub.subscribe()
    sub.watch([str(tmp_path / "state.db")])
    _settle(sub)
    stop = WakeableEvent()
    results = []

    def waiter() -> None:
        results.append(sub.wait(stop, 0.05, 3600.0))

    thread = threading.Thread(target=waiter, daemon=True)
    thread.start()
    (tmp_path / "state.db").write_bytes(b"x")
    thread.join(timeout=10.0)
    assert results == [False]

    thread = threading.Thread(target=waiter, daemon=True)
    thread.start()
    stop.set()
    thread.join(timeout=10.0)
    assert not thread.is_alive()
    assert results == [False, True]


def test_a_wait_keeps_the_callers_own_timer_when_the_stop_event_cannot_wake_it(hub, tmp_path):
    sub = hub.subscribe()
    sub.watch([str(tmp_path / "state.db")])
    _settle(sub)
    assert sub.wait(threading.Event(), 0.05, 3600.0) is False
