"""Decides when a job runs for its waiting events. One lane (task) per profile and job reference, so events that arrive
during a run ask for one more pass, not one each. Lanes hold no event: everything here can be lost and is rebuilt from
the store by ``_recover``."""

import asyncio
import logging
from collections.abc import Callable, Iterable
from contextlib import AbstractContextManager, suppress
from enum import Enum
from typing import Optional

from gateway.platforms.webhook_inbox import store
from gateway.platforms.webhook_inbox.run import JobEvents

logger = logging.getLogger(__name__)

Profile = Optional[str]


class Gate(Enum):
    """Whether a profile's jobs may start now. ``HOLD`` passes (the gateway boots or drains); ``UNSERVED`` ends the
    lane: another process may own that profile's jobs, and its events are recovered when it is served again."""

    OPEN = "open"
    HOLD = "hold"
    UNSERVED = "unserved"


class _Lane:
    def __init__(self, profile: Profile, events: JobEvents):
        self.profile = profile
        self.events = events
        self.wake = asyncio.Event()
        self.task: Optional[asyncio.Task] = None


class CronEventDispatcher:
    """Driven from the event loop only. ``scope`` enters a profile's runtime scope, ``gate`` answers for a profile, and
    ``served`` lists the profiles this process serves (None is the launch profile), and ``awaited`` says that a coalesce
    or batch window of the job is open, whose end will kick it."""

    busy_retry_seconds = 20.0
    unavailable_retry_seconds = 60.0
    store_retry_seconds = 60.0
    recovery_poll_seconds = 60.0
    boot_poll_seconds = 2.0
    stagger_seconds = 5.0

    def __init__(self, *, scope: Callable[[Profile], AbstractContextManager], gate: Callable[[Profile], Gate],
                 served: Callable[[], Iterable[Profile]], awaited: Callable[[Profile, str], bool]):
        self._scope = scope
        self._gate = gate
        self._served = served
        self._awaited = awaited
        self._lanes: dict[tuple[Profile, str], _Lane] = {}
        self._recovery: Optional[asyncio.Task] = None
        self._stopped = False

    def start(self) -> None:
        self._stopped = False
        if self._recovery is None:
            self._recovery = asyncio.create_task(self._recover_served_profiles())

    def stop(self) -> None:
        """Start no more runs. A run in progress keeps its thread, which records the outcome itself."""
        self._stopped = True
        if self._recovery is not None:
            self._recovery.cancel()
            self._recovery = None
        for lane in self._lanes.values():
            if lane.task is not None:
                lane.task.cancel()
        self._lanes.clear()

    def kick(self, profile: Profile, job_ref: str) -> None:
        """Run the job for its waiting events: now, or once more after the run in progress."""
        if self._stopped:
            return
        lane = self._lanes.get((profile, job_ref))
        if lane is not None:
            lane.wake.set()
            return
        lane = self._lanes[profile, job_ref] = _Lane(profile, JobEvents(
            job_ref, busy_retry_seconds=self.busy_retry_seconds,
            unavailable_retry_seconds=self.unavailable_retry_seconds))
        lane.task = asyncio.create_task(self._drain(lane))

    def running(self, profile: Profile, job_ref: str) -> bool:
        return (profile, job_ref) in self._lanes

    @property
    def idle(self) -> bool:
        return not self._lanes

    async def _drain(self, lane: _Lane) -> None:
        key = (lane.profile, lane.events.job_ref)
        try:
            while True:
                lane.wake.clear()
                delay = await self._pass(lane)
                if delay is None:
                    if lane.wake.is_set():
                        continue
                    return
                with suppress(TimeoutError):
                    await asyncio.wait_for(lane.wake.wait(), delay)
        finally:
            if self._lanes.get(key) is lane:
                del self._lanes[key]

    async def _pass(self, lane: _Lane) -> Optional[float]:
        try:
            gate = self._gate(lane.profile)
            if gate is Gate.UNSERVED:
                return None
            if gate is Gate.HOLD:
                return self.busy_retry_seconds
            # A cron job is a full agent run (minutes); to_thread copies the profile scope's context.
            with self._scope(lane.profile):
                return await asyncio.to_thread(lane.events.run)
        except Exception:
            logger.exception("[webhook] events of job=%s not processed; trying again", lane.events.job_ref)
            return self.store_retry_seconds

    async def _recover_served_profiles(self) -> None:
        """The first look at a profile (this start, or served again after a park) runs every job that has events
        waiting. Later looks only pick up what no lane is left to retry: a run whose lane was cancelled by an adapter
        reconnect, or a claim whose process died meanwhile."""
        recovered: set[Profile] = set()
        while True:
            gates = self._gates()
            recovered = {profile for profile in recovered if gates.get(profile, Gate.UNSERVED) is not Gate.UNSERVED}
            for profile, gate in gates.items():
                if gate is Gate.OPEN and await self._recover(profile, due_only=profile in recovered):
                    recovered.add(profile)
            held = Gate.HOLD in gates.values()
            await asyncio.sleep(self.boot_poll_seconds if held else self.recovery_poll_seconds)

    def _gates(self) -> dict[Profile, Gate]:
        try:
            return {profile: self._gate(profile) for profile in self._served()}
        except Exception:
            logger.exception("[webhook] served profiles not known; waiting events are looked for again later")
            return {}

    async def _recover(self, profile: Profile, *, due_only: bool) -> bool:
        try:
            with self._scope(profile):
                jobs = await asyncio.to_thread(store.recover, due_only=due_only)
        except Exception:
            logger.exception("[webhook] waiting events of profile %s not recovered; trying again", profile or "default")
            return False
        for job_ref in jobs:
            if (profile, job_ref) in self._lanes or self._awaited(profile, job_ref):
                continue
            logger.info("[webhook] job=%s has webhook events waiting", job_ref)
            self.kick(profile, job_ref)
            await asyncio.sleep(self.stagger_seconds)
        return True
