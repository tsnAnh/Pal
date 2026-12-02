from __future__ import annotations

import asyncio
import logging
import threading
from typing import Optional

from utils.file_events import FileEventHub, shared_hub

logger = logging.getLogger("gateway.run")

PLANNED_STOP_IDLE_SECONDS = 30.0


def run_planned_stop_watcher(
    stop_event: threading.Event, runner, loop: asyncio.AbstractEventLoop, shutdown_handler, *,
    poll_interval: float = 0.5, hub: Optional[FileEventHub] = None) -> None:
    """Poll for the planned-stop marker and trigger graceful shutdown (Windows lacks
    ``add_signal_handler``, so ``hermes gateway stop`` would never drain). Runs everywhere; on POSIX
    the signal handler consumes the marker first and ``_running``/``_draining`` guard re-triggers.

    On Windows, ``asyncio.add_signal_handler`` raises NotImplementedError for SIGTERM/SIGINT, so the
    standard signal-driven shutdown path never runs when ``hermes gateway stop`` signals the gateway. The
    consequence is that the drain loop is skipped — in-flight agent sessions are killed mid-turn and
    ``resume_pending`` is never set, so the next gateway boot has no idea those sessions need to be
    auto-resumed (issue #33778, v0.13.0 session-resume feature broken on native Windows).
    """
    from gateway.status import (
        _get_planned_stop_marker_path, planned_stop_marker_targets_self)
    marker_path = _get_planned_stop_marker_path()
    subscription = (hub or shared_hub()).subscribe()
    subscription.watch([str(marker_path)])
    try:
        while not stop_event.is_set():
            marker_present = False
            try:
                marker_present = marker_path.exists()
                if (
                    marker_present
                    and not getattr(runner, "_draining", False)
                    and getattr(runner, "_running", False)):
                    # A marker may target a PREVIOUS instance that exited before stop() cleaned up;
                    # firing on it means an "UNKNOWN" exit and a watchdog crash-loop; probe unlinks stale.
                    # A marker existing is NOT sufficient — it may have been written for a PREVIOUS gateway
                    # instance (different PID) and left behind because that process exited before the CLI's
                    # stop() could clean it up. Firing the handler on a stale/foreign marker drives the gateway
                    # into shutdown, then consume_planned_stop_marker_for_self() correctly reports a PID
                    # mismatch — but by then we're already stopping, so it's logged as an unexpected "UNKNOWN"
                    # exit and the watchdog crash-loops the gateway (issue #34597, a regression from PR #33798
                    # which added this watcher without the PID check). Only fire when the marker actually
                    # targets us. The probe is non-destructive on a match (the handler does the authoritative
                    # consume on the loop thread) and self-heals by unlinking stale/malformed markers so they
                    # cannot wedge a freshly booted gateway.
                    if not planned_stop_marker_targets_self():
                        subscription.wait(stop_event, poll_interval, poll_interval)
                        continue
                    # Same path as a real signal; the handler consumes the marker (validates pid + start_time).
                    loop.call_soon_threadsafe(shutdown_handler, None)
                    break
            except Exception as _e:
                logger.debug("Planned-stop watcher tick error: %s", _e, exc_info=True)
            subscription.wait(stop_event, poll_interval, poll_interval if marker_present else PLANNED_STOP_IDLE_SECONDS)
    finally:
        subscription.close()
