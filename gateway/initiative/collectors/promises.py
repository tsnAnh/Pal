from __future__ import annotations

import time
from collections.abc import Mapping
from pathlib import Path

from gateway import commitments_wake
from gateway.initiative.signals import Collected, Signal


class Promises:
    name = "promises"
    interval_seconds = 300

    def available(self, home: Path) -> bool:
        return (Path(home) / "state.db").is_file()

    def collect(self, home: Path, cursor: Mapping[str, object] | None, now: float) -> Collected:
        reports = commitments_wake.pending_reports(home, now)
        keys = sorted(report.producer_key for report in reports)
        if cursor is None:
            return Collected((), {"seen": keys})
        seen = set(cursor.get("seen") or ())
        fresh = [report for report in reports if report.producer_key not in seen]
        return Collected(tuple(self._signal(report, now) for report in fresh), {"seen": keys})

    def _signal(self, report: commitments_wake.Report, now: float) -> Signal:
        offer = report.offer()
        return Signal(key=report.producer_key, source=self.name, story=f"promise:{report.commitment.id}",
                      text=f"{offer.title}\n{offer.body}", at=now, trusted=True)

    def still_true(self, home: Path, signal: Signal) -> bool:
        return signal.key in {report.producer_key for report in commitments_wake.pending_reports(home, time.time())}


COLLECTOR = Promises()
