from __future__ import annotations

import logging
from collections.abc import Iterable
from typing import Any

from session_rules.turns import flatten_message_text
from tools.owner_decisions.capture import on_owner_surface

logger = logging.getLogger("run_agent")

_NOTE_PREFIX = "[System: Apps connected for you, from the connection records just now: "
_RULE = (
    "This is newer than your memory, summaries and earlier messages. Use the skill or tools with the id in "
    "brackets. An app not listed here may still work another way, so run its own check or a real read before "
    "you say it is not connected.]"
)


def render_note(services: Iterable[Any]) -> str:
    services = tuple(services)
    ready = ", ".join(f"{s.name} ({s.slug})" for s in services if not s.needs_sign_in) or "none"
    expired = ", ".join(f"{s.name} ({s.slug})" for s in services if s.needs_sign_in)
    return f"{_NOTE_PREFIX}{ready}. " + (f"Needs a new sign-in by the user: {expired}. " if expired else "") + _RULE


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
            or getattr(agent, "_delegate_depth", 0) > 0 or not on_owner_surface()):
        return False
    try:
        from tui_gateway.connector_status import service_connections
        services = service_connections()
    except Exception as exc:  # health: allow BLE001 -- an unreadable connection record must not stop the turn; the message may echo credentials
        logger.warning("connected services note skipped: %s", type(exc).__name__)
        return False
    told = _last_note(messages)
    note = render_note(services)
    if told is None and not services or told is not None and told.startswith(note):
        return False
    agent._connected_services_note = note
    logger.info("Session %s: telling the model which apps are connected (%d).",
                getattr(agent, "session_id", None), len(services))
    return True
