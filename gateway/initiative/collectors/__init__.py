"""Collectors, by name. Each watches one source and speaks the ``Signal`` contract; none calls a model.

- ``promises``: what the bot promised and is now due, overdue, stuck or done.
- ``routines``: routines that keep failing, and questions they asked that nobody answered.
- ``mail``: new inbox mail that passes the noise filter, from a connected Google account or a himalaya mailbox.
- ``calendar``: new, moved and cancelled events, double bookings, and prep for what starts within the hour.
- ``github``: review requests, mentions, assignments, and the review, check and merge state of the owner's pull requests.
"""

from __future__ import annotations

import importlib
import logging
from collections.abc import Mapping

from gateway.initiative.signals import Collector

logger = logging.getLogger(__name__)

MODULES: Mapping[str, str] = {
    "promises": "gateway.initiative.collectors.promises",
    "routines": "gateway.initiative.collectors.routines",
    "mail": "gateway.initiative.collectors.mail",
    "calendar": "gateway.initiative.collectors.calendar",
    "github": "gateway.initiative.collectors.github",
}

_loaded: dict[str, Collector] = {}
_refused: set[str] = set()


def registry() -> dict[str, Collector]:
    for name, module in MODULES.items():
        if name in _loaded or name in _refused:
            continue
        try:
            _loaded[name] = importlib.import_module(module).COLLECTOR
        except Exception as exc:
            _refused.add(name)
            logger.warning("Initiative collector %s is unavailable (%s)", name, type(exc).__name__)
            logger.debug("Initiative collector %s import failure detail", name, exc_info=True)
    return dict(_loaded)
