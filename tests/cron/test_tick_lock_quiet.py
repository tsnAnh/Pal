"""Taking the per-home tick lock must not look like a write to anything watching the cron directory.

``open(lock_file, "w")`` truncated the lock file on every tick of every profile, and each truncation woke
the change watcher and the delivery-queue watcher through the file-event hub: 24 wakes a minute at 25
idle profiles. The lock is an flock; its file never carries content.
"""
from __future__ import annotations

from cron.scheduler import _acquire_tick_lock, _release_tick_lock
from tests.waiting import wait_until
from utils.file_events import FileEventHub

QUIET_S = 0.6


def test_retaking_the_tick_lock_wakes_no_directory_watcher_and_still_excludes_a_second_ticker(tmp_path):
    lock_file = tmp_path / ".tick.lock"
    _release_tick_lock(_acquire_tick_lock(lock_file))

    hub = FileEventHub(step_ms=20, debounce_ms=40, resync_s=3600.0, retry_s=0.2)
    try:
        watcher = hub.subscribe()
        watcher.watch([str(lock_file)])
        wait_until(lambda: watcher.live, what="the OS watcher to start")
        while watcher.event.wait(QUIET_S):
            watcher.event.clear()

        held = _acquire_tick_lock(lock_file)
        assert held is not None
        assert _acquire_tick_lock(lock_file) is None, "a second ticker must not get the lock"
        _release_tick_lock(held)
        again = _acquire_tick_lock(lock_file)
        assert again is not None
        _release_tick_lock(again)
        assert not watcher.event.wait(QUIET_S), "taking the lock must not wake a directory watcher"

        (tmp_path / "jobs.json").write_bytes(b"{}")
        assert watcher.event.wait(5.0), "the watcher does see real writes in that directory"
    finally:
        hub.close()
