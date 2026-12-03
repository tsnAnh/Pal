from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path

from gateway.initiative import chat
from gateway.initiative.signals import Collected, Signal

FAILING_BUCKETS = (30, 10, 3)
DECISION_WINDOW_SECONDS = 72 * 60 * 60
DECISION_WAIT_SECONDS = 24 * 60 * 60
QUESTION_CHARS = 200
_ASKS = re.compile(r"\b(approve|approval|confirm|decide|decision|go ahead|ok to|okay to|want me to|should i|shall i"
                   r"|duyệt|xác nhận|đồng ý|quyết định|có muốn|có cần|được không|có nên|chọn)\b",
                   re.IGNORECASE)


def _bucket(streak: int) -> int:
    return next((bucket for bucket in FAILING_BUCKETS if streak >= bucket), 0)


def asks_for_decision(output: str) -> str | None:
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    last = lines[-1].rstrip("*_` ") if lines else ""
    return last if last.endswith("?") and _ASKS.search(last) else None


def _epoch(value) -> float | None:
    try:
        return datetime.fromisoformat(value).timestamp() if isinstance(value, str) else None
    except ValueError:
        return None


class Routines:
    name = "routines"
    interval_seconds = 600

    def available(self, home: Path) -> bool:
        return (Path(home) / "cron" / "jobs.json").is_file()

    def collect(self, home: Path, cursor: Mapping[str, object] | None, now: float) -> Collected:
        from cron.jobs import load_jobs, use_cron_store
        with use_cron_store(home):
            jobs = [job for job in load_jobs() if job.get("enabled", True) and job.get("state") != "paused"]
            failing = {str(job["id"]): _bucket(int(job.get("failure_streak") or 0)) for job in jobs}
            failing = {job_id: bucket for job_id, bucket in failing.items() if bucket}
            if cursor is None:
                return Collected((), {"failing": failing, "since": now})
            seen = cursor.get("failing") or {}
            since = float(cursor.get("since") or now)
            signals = [self._failing(job, failing[str(job["id"])], now) for job in jobs
                       if failing.get(str(job["id"]), 0) > seen.get(str(job["id"]), 0)]
            signals += self._unanswered(home, jobs, since, now)
        return Collected(tuple(signals), {"failing": failing, "since": since})

    def _failing(self, job: dict, bucket: int, now: float) -> Signal:
        from cron.job_title import job_title
        failure = job.get("last_failure") or {}
        stamp = int(failure.get("at") or now)
        detail = str(failure.get("detail") or job.get("last_error") or "no detail recorded")[:QUESTION_CHARS]
        title = job_title(job)
        return Signal(key=f"routine:{job['id']}:failing:{bucket}:{stamp}", source=self.name,
                      story=f"routine:{job['id']}", at=now,
                      text=f"Routine \"{title}\" has failed {int(job.get('failure_streak') or 0)} runs in a row.\n"
                           f"Last failure: {detail}")

    def _unanswered(self, home: Path, jobs: list[dict], since: float, now: float) -> list[Signal]:
        from cron import run_history
        from cron.job_title import job_title
        chat_id = chat.bot_chat_id(home)
        found = []
        for job in jobs:
            for run in run_history.list_job_runs(str(job["id"]), limit=1):
                finished = _epoch(run.get("finished_at"))
                if (chat_id is None or run.get("status") != "succeeded" or not run.get("has_output")
                        or finished is None or finished < max(since, now - DECISION_WINDOW_SECONDS)
                        or now - finished < DECISION_WAIT_SECONDS
                        or chat.owner_replied_between(home, chat_id, finished, now)):
                    continue
                try:
                    question = asks_for_decision(run_history.read_run_output(str(job["id"]), run["run_id"])["output"])
                except run_history.RunNotFound:
                    continue
                if question:
                    found.append(Signal(
                        key=f"routine:{job['id']}:decision:{int(finished)}", source=self.name,
                        story=f"routine:{job['id']}", at=now,
                        text=f"Routine \"{job_title(job)}\" asked for a decision a day ago and got no answer.\n"
                             f"It asked: {question[:QUESTION_CHARS]}"))
        return found

    def still_true(self, home: Path, signal: Signal) -> bool:
        return True


COLLECTOR = Routines()
