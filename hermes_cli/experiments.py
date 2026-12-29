"""Feature tests. Never use them for entitlements.

This install joins none of upstream's tests: every test answers its control group and nothing is drawn,
written or sent. ``experiments.<name>: on`` in config.yaml turns one feature on by hand.
"""
from __future__ import annotations

from typing import Literal


def experiment_group(name: str) -> Literal["on", "off"] | None:
    """The user's own choice for *name*, else the control half; None for a name that is no test."""
    from hermes_cli.config import load_config_readonly
    from hermes_cli.config_read_errors import section_mapping
    from hermes_cli.observability.shared_metrics_experiments import EXPERIMENTS

    if name not in EXPERIMENTS:
        return None
    chosen = section_mapping(load_config_readonly(), "experiments").get(name)
    return "on" if chosen is True or str(chosen).strip().lower() == "on" else "off"
