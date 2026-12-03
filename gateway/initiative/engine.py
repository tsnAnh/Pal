from __future__ import annotations

import inspect
import logging
import time
import uuid
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from gateway.initiative import delivery, notice
from gateway.initiative.plan import MAX_AGE_SECONDS, MAX_PENDING, plan
from gateway.initiative.settings import Settings, load_settings
from gateway.initiative.signals import Collected, Collector, Signal
from gateway.initiative.store import Pending, Round, RoundState, Store
from gateway.initiative.turns import NotAdmitted, Outcome, Result, Turns

logger = logging.getLogger(__name__)

MAX_SIGNALS_PER_COLLECTION = 50
MAX_BACKOFF_SECONDS = 6 * 60 * 60
ADMIT_GIVE_UP_SECONDS = 30 * 60
TURN_LOST_AFTER_SECONDS = 6 * 60 * 60
MAX_ATTEMPTS = 2
SUMMARY_CHARS = 240


def _backoff(interval: int, failures: int) -> float:
    return min(interval * 2 ** failures, MAX_BACKOFF_SECONDS)


def _bounded(signals: Sequence[Signal], now: float) -> tuple[Signal, ...]:
    live = [s for s in signals if now - s.at <= MAX_AGE_SECONDS]
    live.sort(key=lambda s: not s.urgent)
    return tuple(live[:MAX_SIGNALS_PER_COLLECTION])


def _still_true(collector: Collector | None, home: Path, signal: Signal) -> bool:
    check = getattr(collector, "still_true", None)
    if check is None:
        return True
    try:
        positional = [p for p in inspect.signature(check).parameters.values()
                      if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)]
        return bool(check(home, signal) if len(positional) >= 2 else check(signal))
    except Exception as exc:
        logger.debug("Initiative still_true failed for %s (%s)", signal.source, type(exc).__name__, exc_info=True)
        return True


def _summary(text: str) -> str:
    clean = " ".join(text.split())
    return clean if len(clean) <= SUMMARY_CHARS else clean[:SUMMARY_CHARS - 3] + "..."


class Engine:
    def __init__(self, registry: Callable[[], Mapping[str, Collector]], turns: Turns,
                 clock: Callable[[], float] = time.time,
                 verdicts=delivery.verdicts, push=delivery.push) -> None:
        self._registry, self._turns, self._clock = registry, turns, clock
        self._verdicts, self._push = verdicts, push
        self._maintained: dict[Path, float] = {}
        self._outcomes = {
            Outcome.WAITING: self._waiting, Outcome.SPOKE: self._spoke, Outcome.SILENT: self._silent,
            Outcome.INTERRUPTED: self._retry, Outcome.FAILED: self._retry, Outcome.LOST: self._lost,
        }

    def run(self, home) -> str:
        home = Path(home).resolve()
        settings = load_settings(home)
        if not settings.enabled:
            return "disabled"
        if not self._turns.owned(home):
            return "no_owner"
        now = self._clock()
        store = Store(home)
        self._maintain(home, store, now)
        self._collect(home, store, settings, now)
        flight = store.in_flight()
        if flight is not None:
            return self._drive(home, store, flight, now)
        return self._start(home, store, settings, now)

    def _maintain(self, home: Path, store: Store, now: float) -> None:
        if now - self._maintained.get(home, 0.0) >= 3600:
            store.maintain(now)
            self._maintained[home] = now

    def _collect(self, home: Path, store: Store, settings: Settings, now: float) -> None:
        for name, collector in self._registry().items():
            if settings.allows(name):
                self._collect_one(home, store, name, collector, now)

    def _collect_one(self, home: Path, store: Store, name: str, collector: Collector, now: float) -> None:
        state = store.collector(name)
        if state is not None and (now < state.retry_at or now - state.collected_at < collector.interval_seconds):
            return
        try:
            if not collector.available(home):
                return
            cursor = None if state is None else state.cursor
            collected = collector.collect(home, cursor, now)
            signals = () if cursor is None else _bounded(collected.signals, now)
            store.save_collection(name, collected.cursor, signals, now)
        except Exception as exc:
            failures = store.note_failure(name, now, lambda n: _backoff(collector.interval_seconds, n))
            log = logger.warning if failures == 1 else logger.debug
            log("Initiative collector %s failed (%s); backing off", name, type(exc).__name__)
            logger.debug("Initiative collector %s failure detail", name, exc_info=True)

    def _start(self, home: Path, store: Store, settings: Settings, now: float) -> str:
        store.trim_pending(MAX_PENDING, now)
        pending = store.pending()
        if not pending:
            return "idle"
        allowed = [item for item in pending if settings.allows(item.signal.source)]
        store.drop([item.signal.key for item in pending if item not in allowed], now)
        chat_id = self._turns.locate(home)
        normal, urgent = self._verdicts(home, settings, now)
        busy = bool(allowed) and chat_id is not None and self._turns.busy(home, chat_id, now)
        decided = plan(allowed, now=now, normal=normal, urgent=urgent, busy=busy, has_chat=chat_id is not None)
        store.drop(decided.drop, now)
        if not decided.batch:
            return decided.wait or "idle"
        batch = self._current(home, store, decided.batch, now)
        if not batch:
            return "idle"
        return self._claim(home, store, batch, chat_id, now)

    def _current(self, home: Path, store: Store, batch: Sequence[Pending], now: float) -> list[Pending]:
        registry = self._registry()
        stale = [item for item in batch if not _still_true(registry.get(item.signal.source), home, item.signal)]
        store.drop([item.signal.key for item in stale], now)
        return [item for item in batch if item not in stale]

    def _claim(self, home: Path, store: Store, batch: Sequence[Pending], chat_id: str, now: float) -> str:
        from gateway.run_notifications import _mark_internal_notification
        stories = store.stories(list(dict.fromkeys(item.signal.story for item in batch)))
        reactions = delivery.reactions(home, store.recent_told(delivery.REACTION_ROUNDS), chat_id, now)
        text = _mark_internal_notification(notice.build(
            batch, stories, reactions, now=now, autonomy_line=delivery.autonomy_line(home)))
        round_id = uuid.uuid4().hex
        store.claim_round(round_id, text, chat_id, [item.signal.key for item in batch], now)
        logger.info("Initiative round %s claimed %d signal(s)", round_id[:8], len(batch))
        flight = store.in_flight()
        return self._drive(home, store, flight, now) if flight is not None else "claimed"

    def _drive(self, home: Path, store: Store, flight: Round, now: float) -> str:
        if flight.state is RoundState.CLAIMED:
            return self._admit(home, store, flight, now)
        result = self._turns.result(home, flight.admission_id)
        return self._outcomes[result.outcome](home, store, flight, result, now)

    def _admit(self, home: Path, store: Store, flight: Round, now: float) -> str:
        try:
            admission_id = self._turns.admit(home, flight.chat_id, flight.seed, flight.notice)
        except NotAdmitted as exc:
            logger.debug("Initiative round %s not admitted (%s)", flight.round_id[:8], exc)
            if now - flight.created_at > ADMIT_GIVE_UP_SECONDS:
                store.release_round(flight.round_id, now)
                return "released"
            return "admit_waiting"
        store.mark_admitted(flight.round_id, admission_id, now)
        return "admitted"

    def _waiting(self, home: Path, store: Store, flight: Round, result: Result, now: float) -> str:
        if now - (flight.admitted_at or flight.created_at) > TURN_LOST_AFTER_SECONDS:
            return self._lost(home, store, flight, result, now)
        return "turn_running"

    def _spoke(self, home: Path, store: Store, flight: Round, result: Result, now: float) -> str:
        offer_id = None
        try:
            offer_id = self._push(home, flight.round_id, result.text)
        except Exception as exc:
            logger.warning("Initiative push failed (%s); the message is in the chat", type(exc).__name__)
            logger.debug("Initiative push failure detail", exc_info=True)
        stories = list(dict.fromkeys(signal.story for signal in store.round_signals(flight.round_id)))
        store.finish_round(flight.round_id, RoundState.TOLD, now, summary=_summary(result.text), offer_id=offer_id,
                           stories=stories)
        return "told"

    def _silent(self, home: Path, store: Store, flight: Round, result: Result, now: float) -> str:
        store.finish_round(flight.round_id, RoundState.SILENT, now)
        return "silent"

    def _retry(self, home: Path, store: Store, flight: Round, result: Result, now: float) -> str:
        if flight.attempt < MAX_ATTEMPTS:
            store.retry_round(flight.round_id)
            return "retrying"
        return self._lost(home, store, flight, result, now)

    def _lost(self, home: Path, store: Store, flight: Round, result: Result, now: float) -> str:
        store.finish_round(flight.round_id, RoundState.FAILED, now)
        logger.warning("Initiative round %s ended without a message (%s)", flight.round_id[:8], result.outcome.value)
        return "failed"
