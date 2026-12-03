from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from pathlib import Path

from gateway.initiative.collectors._google import GMAIL_SCOPES, GoogleApi, SessionFactory, authorized_session, token_grants
from gateway.initiative.collectors._support import (
    PASS_BUDGET_SECONDS, CliRunner, CollectorError, Deadline, cap_signals, run_cli)
from gateway.initiative.collectors.mail_filter import MailSource, Polled, mail_signal, triage
from gateway.initiative.collectors.mail_gmail import GmailSource
from gateway.initiative.collectors.mail_imap import ImapSource, himalaya_ready
from gateway.initiative.signals import Collected, Signal

MAX_AGE_SECONDS = 72 * 3600


class MailCollector:
    name = "mail"
    interval_seconds = 300

    def __init__(self, *, runner: CliRunner = run_cli, session_factory: SessionFactory = authorized_session,
                 budget: float = PASS_BUDGET_SECONDS, clock: Callable[[], float] = time.monotonic) -> None:
        self._runner = runner
        self._sessions = session_factory
        self._budget = budget
        self._clock = clock

    def available(self, home: Path) -> bool:
        return token_grants(home, GMAIL_SCOPES) or himalaya_ready(home)

    def collect(self, home: Path, cursor: Mapping[str, object] | None, now: float) -> Collected:
        source = self._source(home)
        if cursor is None or cursor.get("backend") != source.kind:
            return Collected((), source.baseline())
        polled = source.poll(cursor, now)
        return Collected(self._signals(source, polled, now), polled.cursor)

    def still_true(self, home: Path, signal: Signal) -> bool:
        parts = signal.key.split(":")
        if len(parts) != 4 or parts[1] not in ("gmail", "imap"):
            return True
        source = self._source(home)
        if source.kind != parts[1]:
            return True
        try:
            return source.still_pending(parts[2], signal.story.removeprefix("mail:"), signal.at)
        except CollectorError:
            return True

    def _source(self, home: Path) -> MailSource:
        deadline = Deadline(self._budget, self._clock)
        if token_grants(home, GMAIL_SCOPES):
            return GmailSource(GoogleApi(home, deadline, self._sessions))
        if himalaya_ready(home):
            return ImapSource(home, deadline, self._runner)
        raise CollectorError("no mail account is connected")

    @staticmethod
    def _signals(source: MailSource, polled: Polled, now: float) -> tuple[Signal, ...]:
        signals: list[Signal] = []
        for item in sorted(polled.items, key=lambda i: i.at):
            if now - item.at > MAX_AGE_SECONDS:
                continue
            verdict = triage(item, lambda item=item: source.thread(item))
            if verdict is not None:
                signals.append(mail_signal(item, verdict))
        return cap_signals(signals, lambda more: _overflow(signals, more, now))


def _overflow(signals: list[Signal], more: int, now: float) -> Signal:
    return Signal(key=f"mail:more:{signals[0].key.rsplit(':', 1)[-1]}:{signals[-1].key.rsplit(':', 1)[-1]}", source="mail", story="mail:more",
                  text=f"and {more} more messages that look relevant", at=now, trusted=True)


COLLECTOR = MailCollector()
