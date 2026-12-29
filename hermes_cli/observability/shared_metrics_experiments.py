"""Retired feature tests in the shared metrics.

This install joins no test: the daily snapshot says ``none`` for each and no offer is counted. The names and values
stay because the schema is add-only: a row an earlier version counted must still package.

The contract imports this module at load time, so it never imports the contract at module level.
"""

from __future__ import annotations

EXPERIMENTS = ("routine_offer",)
EXPERIMENT_SNAPSHOT_DIMENSIONS = {f"experiment_{name}": frozenset({"none", "off", "on"}) for name in EXPERIMENTS}

ROUTINE_OFFER_METRIC = "hermes.routine_offer.count"
ROUTINE_OFFER_EVENTS = frozenset({"accepted", "declined", "shown"})


def experiment_snapshot_fields() -> dict[str, str]:
    return dict.fromkeys(EXPERIMENT_SNAPSHOT_DIMENSIONS, "none")
