from __future__ import annotations

import logging
from collections.abc import Iterable, Sequence
from typing import TYPE_CHECKING, Any

from agent.safe_worker_policy import worker_config_snapshot
from session_rules.turns import flatten_message_text
from tools.owner_decisions.capture import on_owner_surface

if TYPE_CHECKING:
    from tools.connector_access import State

logger = logging.getLogger("run_agent")

_NOTE_PREFIX = "[System: Apps connected for you, from the connection records just now: "
_RULE = (
    "This is newer than your memory, summaries and earlier messages. Use the skill or tools with the id in "
    "brackets. An app not listed here may still work another way, so run its own check or a real read before "
    "you say it is not connected."
)
_ASK = (
    " To use an app that needs the owner's permission or is not connected, call secure_form with kind permission, its id "
    "as service and one sentence on why as purpose: the owner gets a card, and their answer arrives by itself."
)


def _named(apps: Iterable[Any]) -> str:
    return ", ".join(f"{app.name} ({app.slug})" for app in apps)


def render_note(services: Sequence[Any], apps: Sequence[tuple[Any, State]] = (), *, can_ask: bool = False) -> str:
    from tools.connector_access import State  # health: allow PLC0415 -- the permission stack loads on the first turn, not at agent import

    states = {app.slug: state for app, state in apps}
    usable = [s for s in services if states.get(s.slug) is not State.NEEDS_PERMISSION]
    listed = {service.slug for service in services}
    custom = [app for app, state in apps if state is State.ALLOWED and app.slug not in listed]
    ready = _named([*(s for s in usable if not s.needs_sign_in), *custom]) or "none"
    sections = (
        ("Needs a new sign-in by the user", _named(s for s in usable if s.needs_sign_in)),
        ("Connected, but the owner has not allowed them for you", _named(a for a, s in apps if s is State.NEEDS_PERMISSION)),
        ("Not connected", _named(a for a, s in apps if s is State.NOT_CONNECTED)),
    )
    return f"{_NOTE_PREFIX}{ready}. " + "".join(f"{label}: {names}. " for label, names in sections if names) + _RULE + (
        _ASK if can_ask else "") + "]"


def _last_note(messages: Any) -> str | None:
    for msg in reversed(messages or []):
        if not isinstance(msg, dict) or msg.get("role") != "user":
            continue
        sidecar = msg.get("api_content")
        text = (sidecar if isinstance(sidecar, str) else "") + "\n" + flatten_message_text(msg.get("content"))
        if _NOTE_PREFIX in text:
            return _NOTE_PREFIX + text.rsplit(_NOTE_PREFIX, 1)[1]
    return None


def stage_connected_services_note(agent: Any, messages: Any) -> bool:
    if (getattr(agent, "provider", None) == "moa" or getattr(agent, "api_mode", None) == "codex_app_server"
            or getattr(agent, "_delegate_depth", 0) > 0 or worker_config_snapshot() is not None or not on_owner_surface()):
        return False
    try:
        from tools.connector_access import listing
        from tui_gateway.connector_status import service_connections
        services = service_connections()
        apps = listing()
    except Exception as exc:  # health: allow BLE001 -- an unreadable connection record must not stop the turn; the message may echo credentials
        logger.warning("connected services note skipped: %s", type(exc).__name__)
        return False
    told = _last_note(messages)
    can_ask = "secure_form" in (getattr(agent, "enabled_toolsets", None) or ())
    note = render_note(services, apps, can_ask=can_ask)
    if told is None and not services and not can_ask or told is not None and told.startswith(note):
        return False
    agent._connected_services_note = note
    logger.info("Session %s: telling the model which apps are connected (%d).",
                getattr(agent, "session_id", None), len(services))
    return True
