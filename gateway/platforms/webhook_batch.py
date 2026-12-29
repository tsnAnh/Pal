"""Opt-in event batching for ``cron_job`` webhook routes (route ``batch`` block).

Without it every accepted event asks for a run of its own. With ``batch`` the events for one (profile, job)
pair are given to ONE run, after a quiet window, at ``max_events``, or on a manual flush. Unlike ``coalesce``
it needs no key: every event of the job shares the window.

Timing only: the events themselves are stored in ``webhook_inbox`` before they get here, and the run reads
them from there. That store also drops provider retries, and its dispatcher holds the next run while one is
in progress. So a window that is lost (a reconnect, a crash) loses no event: recovery starts the job.
Only ever driven from the aiohttp event loop, so there is no locking.
"""

from __future__ import annotations

import asyncio
import logging
import math
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

logger = logging.getLogger(__name__)

DEFAULT_WINDOW_SECONDS = 30.0
DEFAULT_MAX_WAIT_SECONDS = 300.0
DEFAULT_MAX_EVENTS = 20
_MAX_EVENTS_CEILING = 200

BatchKey = tuple[Optional[str], str]


def validate_batch_config(route_name: str, route: dict) -> None:
    """Startup validation of a route's ``batch`` block; ``cron_job`` routes only."""
    batch = route.get("batch")
    if batch is None:
        return
    if not isinstance(batch, dict):
        raise ValueError(f"[webhook] Route '{route_name}' batch must be a mapping (window_seconds, "
                         f"max_wait_seconds, max_events).")
    if not route.get("cron_job"):
        raise ValueError(f"[webhook] Route '{route_name}' sets batch without cron_job. Batching queues events "
                         f"for one cron job run; agent routes use coalesce instead.")
    for name in ("window_seconds", "max_wait_seconds"):
        value = batch.get(name)
        if value is not None and (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            or value <= 0
        ):
            raise ValueError(f"[webhook] Route '{route_name}' batch.{name} must be a positive number, got {value!r}.")
    max_events = batch.get("max_events")
    if max_events is not None and (isinstance(max_events, bool) or not isinstance(max_events, int)
                                   or not 1 <= max_events <= _MAX_EVENTS_CEILING):
        raise ValueError(f"[webhook] Route '{route_name}' batch.max_events must be an integer from 1 to "
                         f"{_MAX_EVENTS_CEILING}, got {max_events!r}.")


@dataclass
class _Window:
    first_at: float
    delivery_ids: list[str] = field(default_factory=list)
    timer: Optional[asyncio.Task] = None


class CronEventBatcher:
    """``start(profile, job_ref)`` runs the job for its stored events, now or right after the run in progress;
    ``running(profile, job_ref)`` says whether one is. A profile of None is the gateway's own."""

    def __init__(self, start: Callable[[Optional[str], str], None], running: Callable[[Optional[str], str], bool],
                 clock: Callable[[], float]):
        self._start = start
        self._running = running
        self._clock = clock
        self._pending: dict[BatchKey, _Window] = {}

    def waits(self, key: BatchKey) -> bool:
        return key in self._pending

    def status(self, key: BatchKey) -> dict[str, Any]:
        window = self._pending.get(key)
        delivery_ids = list(window.delivery_ids) if window else []
        return {"pending": len(delivery_ids), "delivery_ids": delivery_ids, "running": self._running(*key)}

    def add(self, key: BatchKey, delivery_id: str, settings: dict) -> dict[str, Any]:
        """Count one stored event into the key's window; returns the key's status with it."""
        window = self._pending.get(key)
        if window is None:
            window = self._pending[key] = _Window(first_at=self._clock())
        window.delivery_ids.append(delivery_id)
        state = self.status(key)
        if window.timer is not None:
            window.timer.cancel()
        if len(window.delivery_ids) >= int(_setting(settings, "max_events", DEFAULT_MAX_EVENTS)):
            self._settle(key, window)
            return state
        quiet = float(_setting(settings, "window_seconds", DEFAULT_WINDOW_SECONDS))
        max_wait = float(_setting(settings, "max_wait_seconds", DEFAULT_MAX_WAIT_SECONDS))
        delay = min(quiet, max(0.0, window.first_at + max_wait - self._clock()))
        window.timer = asyncio.create_task(self._timer(key, window, delay))
        return state

    def flush(self, key: BatchKey) -> dict[str, Any]:
        """Start the pending batch now (or as soon as the running one ends). Idempotent."""
        window = self._pending.get(key)
        if window is None:
            return {**self.status(key), "flushed": 0, "started": False}
        started = not self._running(*key)
        if window.timer is not None:
            window.timer.cancel()
        self._settle(key, window)
        return {**self.status(key), "flushed": len(window.delivery_ids), "started": started}

    def stop(self) -> None:
        """Forget every window. The stored events run after the next start."""
        for window in self._pending.values():
            if window.timer is not None:
                window.timer.cancel()
        self._pending.clear()

    async def _timer(self, key: BatchKey, window: _Window, delay: float) -> None:
        await asyncio.sleep(delay)
        self._settle(key, window)

    def _settle(self, key: BatchKey, window: _Window) -> None:
        # Identity check: a timer or flush holding an already-started batch must not start the next one.
        if self._pending.get(key) is not window:
            return
        del self._pending[key]
        logger.info("[webhook] batch start job=%s profile=%s events=%d deliveries=%s", key[1], key[0] or "default",
                    len(window.delivery_ids), ",".join(window.delivery_ids))
        self._start(*key)


def _setting(settings: dict, name: str, default: float) -> float:
    value = settings.get(name)
    return default if value is None else value


async def handle_batch_control(adapter, request):
    """``POST /webhooks/<route>/batch`` signed like a delivery: ``{"action": "status"}`` returns the
    pending count, ``{"action": "flush"}`` starts the queued batch now. A replay can only start a run
    early or read counts, never add events."""
    from aiohttp import web
    route_name, route_config, profile, error = adapter._resolve_route(request)
    if error is None:
        raw_body, _family, error = await adapter._read_authenticated_body(request, route_name, route_config)
    if error is not None:
        return error
    if not isinstance(route_config.get("batch"), dict):
        return web.json_response({"error": f"Route {route_name} has no batch queue"}, status=404)
    payload = adapter._parse_body(raw_body) if raw_body.strip() else {}
    action = payload.get("action", "status") if isinstance(payload, dict) else None
    key = (profile, str(route_config["cron_job"]))
    if action == "flush":
        state = adapter._batcher.flush(key)
    elif action == "status":
        state = adapter._batcher.status(key)
    else:
        return web.json_response({"error": "action must be 'status' or 'flush'"}, status=400)
    return web.json_response({"route": route_name, "cron_job": key[1], **state}, status=200)
