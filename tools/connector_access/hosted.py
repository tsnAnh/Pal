from __future__ import annotations

import logging
import threading
import time

from hermes_constants import get_hermes_home
from tools.connector_access.record import AccessUnreadable

logger = logging.getLogger(__name__)

LIST_TIMEOUT_SECONDS = 5.0
FRESH_SECONDS = 30.0
RETRY_SECONDS = 60.0
_lock = threading.Lock()
_seen: dict[str, tuple[float, frozenset[str]]] = {}
_reading: dict[str, threading.Event] = {}


def read_connected() -> frozenset[str]:
    from tools.connectors.gateway.errors import ToolGatewayError  # health: allow PLC0415 -- the hosted stack loads on first use
    from tools.connectors.managed import managed_client  # health: allow PLC0415 -- the hosted stack loads on first use
    from tools.managed_tool_gateway import peek_nous_access_token  # health: allow PLC0415 -- the hosted stack loads on first use

    if not peek_nous_access_token():
        return frozenset()
    try:
        items = managed_client(creates_guest=False).list_connectors(timeout=LIST_TIMEOUT_SECONDS)
    except (ToolGatewayError, OSError) as exc:
        raise AccessUnreadable("the hosted connections could not be read") from exc
    return frozenset(str(item["connector"]).lower() for item in items if item.get("connected") and item.get("enabled", True))


def _available() -> bool:
    from tools.connectors.hosted_switch import hosted_enabled  # health: allow PLC0415 -- reads the config stack

    if not hosted_enabled():
        return False
    from tools.managed_tool_gateway import peek_nous_access_token  # health: allow PLC0415 -- the hosted stack loads on first use

    return bool(peek_nous_access_token())


def _read(home: str, done: threading.Event) -> None:
    kept = _seen.get(home, (0.0, frozenset()))[1]
    until = time.monotonic() + RETRY_SECONDS
    try:
        kept = read_connected()
        until = time.monotonic() + FRESH_SECONDS
    except AccessUnreadable:
        logger.info("The hosted connections could not be read; keeping the last known ones", exc_info=True)
    finally:
        with _lock:
            _seen[home] = (until, kept)
            _reading.pop(home, None)
        done.set()


def connected(*, wait: float = 0.0, fresh: bool = False) -> frozenset[str]:
    from agent.memory_provider import spawn_context_thread  # health: allow PLC0415 -- agent imports this package

    if not _available():
        return frozenset()
    home = str(get_hermes_home())
    with _lock:
        known = _seen.get(home)
        if known is not None and known[0] > time.monotonic():
            return known[1]
        done = _reading.get(home)
        if done is None:
            done = _reading[home] = threading.Event()
            spawn_context_thread(_read, name="hosted-connections", args=(home, done)).start()
    if known is None or fresh:
        done.wait(wait)
    with _lock:
        return _seen.get(home, (0.0, frozenset()))[1]
