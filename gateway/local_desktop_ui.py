"""The window bridges for a local viewer's turn on the session authority.

Installed once per process: the process-registry sink (``on_output``) that streams a background
process into its read-only terminal tab (``agent.terminal.output``), routed by the process's ``session_key`` to the owning session's event stream (a background process
outlives the turn that started it), and the ``connection.update`` hook below. Installed per turn on
the cached agent (restored with the other turn sinks): ``drive_preview_callback``, the
``preview.act`` server request ``browser_vault``'s preview target sends, and ``connection_callback``.

Card for ``manage_connections``: ``connection_callback`` publishes ``connection.request`` on the turn, and each later change of an operation is published as ``connection.update`` on the session that owns it (looked up by its session key, the route); the card answers through ``connection.respond`` (``gateway/session_connections.py``).
"""
from __future__ import annotations

import json
import logging
import threading
import time

from hermes_constants import hermes_home_key
from home_retirement import on_retire

logger = logging.getLogger(__name__)

# Agent attributes ``wire`` installs for one local-viewer turn (restored by ``local_viewer_events``).
CALLBACK_ATTRS = ("drive_preview_callback", "connection_callback")

# main: tui_gateway/server.py's preview.act ladder.
_PREVIEW_ACTION_TIMEOUT_S = 45
_PREVIEW_ACTION_PROBE_TIMEOUT_S = 10
_PREVIEW_ACTION_REPROBE_COOLDOWN_S = 30
_PREVIEW_ACTION_BRIDGE_UNAVAILABLE = json.dumps({
    "success": False,
    "error": ("No Hermes window answered the in-app browser request: no app showing this chat has an "
              "in-app browser. Try again in this session after a short cooldown.")})

_lock = threading.Lock()
# canonical session id -> {"state": "answered"|"unanswered", "retry_at": monotonic}
_preview_bridge: dict[str, dict] = {}
# process ``session_key`` -> (authority, canonical session id) of the session that last ran a turn with it
_process_routes: dict[str, tuple] = {}


@on_retire
def _forget_process_routes(home_key: str) -> None:
    """A route holds its chat's whole session owner: a removed profile's go with it."""
    with _lock:
        for key in [k for k, (owner, _sid) in _process_routes.items() if hermes_home_key(owner.profile_id) == home_key]:
            del _process_routes[key]
_process_sinks_installed = False


def _publish_process(session, event_type, payload) -> None:
    """Publish a process event on the stream of the session that owns the process."""
    key = str(getattr(session, "session_key", "") or "") if session is not None else ""
    with _lock:
        route = _process_routes.get(key) if key else None
    if route is None:
        raise RuntimeError("no Hermes desktop window owns this process")
    authority, session_id = route
    live = authority.sessions.get(session_id)
    if live is None:
        raise RuntimeError("the session that owns this process is no longer live")
    live.event_stream.publish(session_id, payload, event_type=event_type)


def _install_process_sinks() -> None:
    """main's ``_wire_desktop_sinks``: live output for background processes (once)."""
    global _process_sinks_installed
    if _process_sinks_installed:
        return
    from terminal_backends.process_registry import process_registry
    if getattr(process_registry, "on_output", None) is None:
        process_registry.on_output = lambda session, chunk: _publish_process(
            session, "agent.terminal.output", {"process_id": session.id, "chunk": chunk})
    _process_sinks_installed = True


def _install_connection_hook() -> None:
    """``connection.update`` for an operation opened by one of our turns, on the session that owns it (same session key and profile, as the sidecar matches its own); any other operation goes to the hook this one wraps (the sidecar's, for its own sessions). Re-wraps whenever another hook replaced it, so install order does not matter."""
    from tools.connectors.operation import ConnectionOperation
    previous = ConnectionOperation.on_change
    if getattr(previous, "_local_desktop_ui", False):
        return

    def on_change(operation, change, snapshot):
        with _lock:
            route = _process_routes.get(operation.session_key)
        live = route[0].sessions.get(route[1]) if route is not None else None
        if route is None or live is None or hermes_home_key(route[0].profile_id) != operation.profile_key:
            if previous is not None:
                previous(operation, change, snapshot)
            return
        from tui_gateway.connector_payload import connector_ui_payload
        payload = {**snapshot, "settled": snapshot.get("settled_at") is not None, **(change or {}),
                   "owner": {"type": "session", "session_id": route[1]}}
        live.event_stream.publish(route[1], connector_ui_payload(payload), event_type="connection.update")

    on_change._local_desktop_ui = True
    ConnectionOperation.on_change = staticmethod(on_change)


def _ask(turn, agent, method, params, timeout):
    """One ``ValueResult`` server request to the session's attached viewers; "" when none answered."""
    from gateway.session_server_requests import ask_viewer
    authority, session_id, _generation = turn._approval_owner
    live = authority.sessions.get(session_id)
    if live is None:
        return ""
    # Automatic window requests (reads, a preview click, the tour) are not handed to a reconnecting
    # viewer again: a second delivery would repeat the action.
    value = ask_viewer(live.event_stream, session_id, method, dict(params), timeout=timeout, replay=False,
                       cancelled=lambda: bool(getattr(agent, "_interrupt_requested", False)))
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def _preview_action(turn, agent, payload) -> str:
    """main's ``_preview_action_request`` ladder: a short probe until the renderer has answered once,
    then the full deadline; an unanswered probe fails fast for a cooldown instead of stacking waits."""
    session_id = turn._approval_owner[1]
    now = time.monotonic()
    with _lock:
        bridge = _preview_bridge.setdefault(session_id, {})
        state = bridge.get("state")
        if state == "unanswered" and now < bridge.get("retry_at", 0):
            return _PREVIEW_ACTION_BRIDGE_UNAVAILABLE
        if state == "unanswered":
            bridge["retry_at"] = now + _PREVIEW_ACTION_REPROBE_COOLDOWN_S
    answer = _ask(turn, agent, "preview.act", payload,
                  _PREVIEW_ACTION_TIMEOUT_S if state == "answered" else _PREVIEW_ACTION_PROBE_TIMEOUT_S)
    with _lock:
        if answer:
            bridge["state"] = "answered"
        elif bridge.get("state") != "answered" and not getattr(agent, "_interrupt_requested", False):
            bridge["state"] = "unanswered"
            bridge["retry_at"] = time.monotonic() + _PREVIEW_ACTION_REPROBE_COOLDOWN_S
    return answer or _PREVIEW_ACTION_BRIDGE_UNAVAILABLE


def wire(turn, agent) -> None:
    """Install the window bridges for one local-viewer turn."""
    owner = getattr(turn, "_approval_owner", None)
    if owner is None:
        return
    try:
        _install_process_sinks()
        _install_connection_hook()
    except Exception:  # health: allow BLE001 -- the window bridges are optional; the turn must run
        logger.warning("Desktop UI sink install failed", exc_info=True)
    publish = turn._publish_execution
    process_key = str(getattr(turn._ctx, "session_key", "") or "")
    if process_key:
        with _lock:
            _process_routes[process_key] = (owner[0], owner[1])
    agent.drive_preview_callback = lambda payload: _preview_action(turn, agent, dict(payload or {}))
    # Fire-and-forget: the tool thread waits on its own operation; the card answers by op_id.
    agent.connection_callback = lambda payload: publish("connection.request", dict(payload)) and None
