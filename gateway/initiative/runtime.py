from __future__ import annotations

import contextlib
import contextvars
import logging
import threading
from pathlib import Path

from gateway.initiative.collectors import registry
from gateway.initiative.engine import Engine
from gateway.initiative.settings import load_settings
from gateway.initiative.turns import BotChat
from tools.daemon_pool import DaemonThreadPoolExecutor

logger = logging.getLogger(__name__)

_executor = DaemonThreadPoolExecutor(max_workers=2, thread_name_prefix="initiative")
_engine = Engine(registry, BotChat())
_lock = threading.Lock()
_active: set[Path] = set()


def _scoped(home: Path):
    from hermes_constants import get_hermes_home
    if Path(get_hermes_home()).resolve() == home:
        return contextlib.nullcontext()
    from gateway.run import _profile_runtime_scope
    return _profile_runtime_scope(home)


def _run(home: Path) -> None:
    try:
        with _scoped(home):
            logger.debug("Initiative pass: %s", _engine.run(home))
    except Exception as exc:
        logger.warning("Initiative pass failed (%s)", type(exc).__name__)
        logger.debug("Initiative pass failure detail", exc_info=True)
    finally:
        with _lock:
            _active.discard(home)


def schedule_pass(home) -> bool:
    home = Path(home).resolve()
    if not load_settings(home).enabled:
        return False
    with _lock:
        if home in _active:
            return False
        _active.add(home)
    _executor.submit(contextvars.copy_context().run, _run, home)
    return True
