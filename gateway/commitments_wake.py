from __future__ import annotations

import functools
import json
import logging
import time
from datetime import datetime
from enum import StrEnum
from pathlib import Path

from gateway import commitments as ledger
from gateway import reach
from gateway.commitments import Commitment, State
from gateway.commitments_capture import settle_cron_runs, settle_stale_messages
from gateway.proactive_scorecard import weekly
from gateway.reach_routes import NON_MESSAGING_SOURCES
from gateway.store_idle_gate import StoreIdleGate
from hermes_constants import get_hermes_home
from hermes_time import now as local_now

logger = logging.getLogger(__name__)

SCRIPT_NAME = "commitments_wake.py"
JOB_NAME = "Promise follow-through"
SCHEDULE = "every 1h"
_EARLIER_SCHEDULE_MINUTES = 15
_follow_up_gate = StoreIdleGate()
WAKE_PROMPT = (
    "The promises listed above are past due. Work on each one now. Then record what happened with the "
    "`commitment` tool: update it with your progress, mark it blocked with what blocks it, who can unblock it "
    "and the next step you prepared, or close it as done with evidence. When a step needs your owner's "
    "approval, do not work around it: mark the promise blocked on your owner with that step prepared as the "
    "next step. Nothing about these promises is posted for you and this run's answer reaches nobody: nobody "
    "hears unless you say it. When a person must act, send them one short message yourself, in their language, "
    "tagging them, where the promise was made (on Slack, reply in that thread; `clarify` reaches your owner), "
    "once. Otherwise, or when no tool of yours reaches them, stay silent. End with a one-line note for the log."
)
_RETIRED_PROMPT_CLAIM = "stuck promises without a message from you"


class Registration(StrEnum):
    REGISTERED = "registered"
    PRESENT = "already present"
    REFUSED = "not allowed on this host"
    FAILED = "failed"


def _stamp(timestamp: float) -> str:
    from hermes_time import get_timezone
    return datetime.fromtimestamp(timestamp, tz=get_timezone()).strftime("%Y-%m-%d %H:%M")


def _has_follow_up_rows(home) -> bool:
    return (bool(ledger.list_for_follow_up(home, closed_since=time.time(), with_auto_messages=False))
            or bool(ledger.open_with_subject(home, ledger.AUTO_MESSAGE_SUBJECT)))


def report_due(home) -> int:
    home = Path(home)
    script = home / "scripts" / SCRIPT_NAME
    scorecard = weekly.enabled(home)
    if scorecard and not script.is_file():
        ensure_job()
    if not script.is_file():
        return 0
    write_gate_script(home)
    if _follow_up_gate.has_work(home, _has_follow_up_rows):
        settle_cron_runs(home, time.time())
        settle_stale_messages(home, time.time())
    if scorecard and (weekly_offer := weekly.offer_due(home, local_now())) is not None:
        reach.offer_threadsafe(home, weekly_offer, wait=False)
        return 1
    return 0


def _needs_work(c: Commitment, now: float) -> bool:
    return c.state is not State.BLOCKED and c.overdue(now) and not c.stuck(now)


def _made_in(c: Commitment) -> str:
    route = c.route
    if not (route.platform and route.chat_id) or route.platform in NON_MESSAGING_SOURCES:
        return ""
    thread = f" thread {route.thread_id}" if route.thread_id else ""
    return f" | made in {route.platform} chat {route.chat_id}{thread}"


def gate(home, now: float) -> str:
    due = [c for c in ledger.list_for_follow_up(home, closed_since=now, with_auto_messages=False)
           if _needs_work(c, now)]
    if not due:
        return json.dumps({"wakeAgent": False})
    lines = ["Past-due promises:"]
    for c in due:
        ledger.record_check(home, c.id)
        lines.append(f"- {c.id} (rev {c.rev}, {c.state.value}, due {_stamp(c.due_at)}): {c.promise}"
                     + (f" | next step: {c.next_step}" if c.next_step else "") + _made_in(c))
    lines.append(json.dumps({"wakeAgent": True}))
    return "\n".join(lines)


def gate_main() -> int:
    print(gate(get_hermes_home(), time.time()))
    return 0


@functools.cache
def _gate_script() -> str:
    from hermes_cli._startup_fast import project_root_str
    return (f"import sys\n\nsys.path.insert(0, {project_root_str()!r})\n\n"
            "from gateway.commitments_wake import gate_main\n\nraise SystemExit(gate_main())\n")


def write_gate_script(home) -> Path:
    from utils import atomic_write_text
    path = Path(home) / "scripts" / SCRIPT_NAME
    body = _gate_script()
    if not path.is_file() or path.read_text(encoding="utf-8-sig") != body:
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(path, body)
    return path


def register_job() -> tuple[Registration, str | None]:
    from tools.context import host_feature_refusal
    if refusal := host_feature_refusal("cron_scripts", "Promise follow-through"):
        return Registration.REFUSED, refusal
    from cron.job_provenance import CREATED_BY_AGENT
    from cron.jobs import _jobs_lock, create_job, load_jobs, update_job
    try:
        write_gate_script(get_hermes_home())
        with _jobs_lock():
            present = [job for job in load_jobs() if job.get("script") == SCRIPT_NAME]
            for job in present:
                if (job.get("schedule") or {}).get("minutes") == _EARLIER_SCHEDULE_MINUTES:
                    update_job(job["id"], {"schedule": SCHEDULE})
                if _RETIRED_PROMPT_CLAIM in (job.get("prompt") or ""):
                    update_job(job["id"], {"prompt": WAKE_PROMPT})
            if present:
                return Registration.PRESENT, None
            create_job(prompt=WAKE_PROMPT, schedule=SCHEDULE, name=JOB_NAME, script=SCRIPT_NAME,
                       deliver="local", created_by=CREATED_BY_AGENT)
    except (OSError, ValueError) as exc:
        logger.warning("Promise follow-through job not scheduled", exc_info=True)
        return (Registration.FAILED,
                f"The follow-up check could not be scheduled ({type(exc).__name__}); the promise is recorded.")
    return Registration.REGISTERED, None


def ensure_job() -> str | None:
    return register_job()[1]


def register_for_profiles(homes) -> dict[str, Registration]:
    """Gateway start: every served profile gets the wake job whether or not it ever promises or turns the weekly
    scorecard on, so an auto-captured promise is followed from its first day. One log line per profile."""
    from gateway.run import _profile_runtime_scope
    outcomes: dict[str, Registration] = {}
    for name, home in homes:
        try:
            with _profile_runtime_scope(Path(home), hydrate_secrets=False):
                outcome, error = register_job()
        except Exception as exc:
            outcome, error = Registration.FAILED, type(exc).__name__
            logger.warning("Promise follow-through job for profile %s not registered", name, exc_info=True)
        outcomes[name] = outcome
        log = logger.warning if outcome is Registration.FAILED else logger.info
        log("Promise follow-through job for profile %s: %s%s", name, outcome.value, f" ({error})" if error else "")
    return outcomes
