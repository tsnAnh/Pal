from __future__ import annotations

import importlib
import logging
from collections.abc import Mapping

from gateway.initiative.signals import Collector

logger = logging.getLogger(__name__)

MODULES: Mapping[str, str] = {
    "promises": "gateway.initiative.collectors.promises",
    "routines": "gateway.initiative.collectors.routines",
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
