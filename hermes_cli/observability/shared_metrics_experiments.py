"""Feature tests in the shared metrics: which half of a test this install is in, and the routine offer's outcomes.

The daily install snapshot carries one field per test, ``experiment_<name>``: ``on``, ``off`` or ``none``
(not in the test). This install is in no test (``hermes_cli/experiments.py``), so it always reports ``none``. ``hermes.routine_offer.count`` counts offers to repeat a finished
task on a schedule: shown, accepted, declined. Never the task, the job or its schedule.

The contract imports this module at load time, so it never imports the contract at module level.
"""

from __future__ import annotations

# Every test, running or finished. A name stays after its test ends: rows that carry it must still package.
EXPERIMENTS = ("routine_offer",)
EXPERIMENT_SNAPSHOT_DIMENSIONS = {f"experiment_{name}": frozenset({"none", "off", "on"}) for name in EXPERIMENTS}

ROUTINE_OFFER_METRIC = "hermes.routine_offer.count"
ROUTINE_OFFER_EVENTS = frozenset({"accepted", "declined", "shown"})


def experiment_snapshot_fields() -> dict[str, str]:
    """A feature turned on by hand is not a randomly drawn half, so it is never reported as one."""
    return {f"experiment_{name}": "none" for name in EXPERIMENTS}


def routine_offer_fields(*, event: str, surface: str) -> dict[str, str] | None:
    from .shared_metrics_contract import execution_surface

    if event not in ROUTINE_OFFER_EVENTS:
        return None
    return {"event": event, "execution_surface": execution_surface({"execution_surface": surface})}
