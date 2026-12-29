"""What an offered routine tells the person who decides on it, computed from the job and nothing else."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Optional

from cron.inbox import INBOX_PLATFORM
from cron.job_title import job_title
from cron.jobs_time import oneshot_instant, zone_for_job
from cron.schedule_describe import CUSTOM_SCHEDULE, _clock, describe_schedule
from hermes_time import now as _hermes_now

_ENDS_WALK_LIMIT = 1000
_PLACES = {"origin": "This chat", INBOX_PLATFORM: "Inbox", "local": "Saved in the routine's history"}
OFFER_PLACES = frozenset(_PLACES)


def delivery_tokens(deliver: Any) -> list[str]:
    return [part.strip() for part in str(deliver or "local").split(",") if part.strip()]


def _moment(value: Any) -> Optional[str]:
    instant = oneshot_instant(value)
    if instant is None:
        return None
    local = instant.astimezone(_hermes_now().tzinfo)
    zone = local.strftime("%Z")
    return f"{local.strftime('%a %b')} {local.day}, {_clock(local.hour, local.minute)}{f' {zone}' if zone else ''}"


def _jitter(job: Mapping[str, Any]) -> str:
    hours, rest = divmod(int(job.get("jitter_seconds") or 0), 3600)
    minutes, seconds = divmod(rest, 60)
    amount = " ".join(f"{count}{unit}" for count, unit in ((hours, "h"), (minutes, "m"), (seconds, "s")) if count)
    return f", each run starts up to {amount} late" if amount else ""


def _ends(job: Mapping[str, Any], first_run: Optional[str]) -> str:
    from cron.jobs import compute_next_run

    times = (job.get("repeat") or {}).get("times")
    if not times:
        return ", until you stop it"
    if times == 1:
        return ", 1 run only"
    if job["schedule"].get("kind") != "cron" or times > _ENDS_WALK_LIMIT:
        return f", {times} runs"
    last = first_run
    for _ in range(times - 1):
        last = compute_next_run(job["schedule"], last, timezone=job.get("timezone")) if last else None
    shown = _moment(last) if last else None
    return f", {times} runs, last {shown}" if shown else f", {times} runs"


def offer_when(job: Mapping[str, Any]) -> str:
    from cron.jobs import compute_next_run

    schedule = job["schedule"]
    kind = schedule.get("kind")
    if kind == "once":
        shown = _moment(oneshot_instant(schedule.get("run_at"), zone_for_job(dict(job))))
        return f"Once, {shown}" if shown else describe_schedule(schedule)
    words = describe_schedule(schedule)
    if words == CUSTOM_SCHEDULE:
        words = f"{CUSTOM_SCHEDULE} ({job.get('schedule_display') or schedule.get('expr')})"
    zone = f" ({job['timezone']} time)" if job.get("timezone") else ""
    if kind == "interval":
        return f"{words}, starting when you add it{_ends(job, None)}"
    first_run = compute_next_run(schedule, timezone=job.get("timezone"))
    shown = _moment(first_run) if first_run else None
    first = f", first run {shown}" if shown else ""
    return f"{words}{zone}{first}{_jitter(job)}{_ends(job, first_run)}"


def offer_task(job: Mapping[str, Any]) -> str:
    skills = [str(skill) for skill in job.get("skills") or ([job["skill"]] if job.get("skill") else [])]
    extras = [
        f"Uses: {', '.join(skills)}" if skills else "",
        f"Checks {job['monitor_url']} first and runs only when it changed" if job.get("monitor_url") else "",
        f"Works in {job['workdir']}" if job.get("workdir") else "",
    ]
    return "\n\n".join(filter(None, (str(job.get("prompt") or "").strip(), "\n".join(filter(None, extras)))))


def _places(deliver: Any) -> str:
    return ", ".join(dict.fromkeys(_PLACES.get(token.lower(), token) for token in delivery_tokens(deliver)))


def offer_sends_to(job: Mapping[str, Any]) -> str:
    places, failures = _places(job.get("deliver")), job.get("failure_deliver")
    if not failures or _places(failures) == places:
        return places
    return f"{places}; failure notices: {_places(failures)}"


def offer_fields(job: Mapping[str, Any]) -> dict[str, str]:
    return {"title": " ".join(job_title(job).split()), "when": offer_when(job), "task": offer_task(job),
            "sends_to": offer_sends_to(job)}
