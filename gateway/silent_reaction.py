from __future__ import annotations

import logging
import threading
from typing import Any

from gateway.bot_peer_notices import automatic_notices_allowed
from gateway.config import Platform

logger = logging.getLogger(__name__)

_accepted: dict[str, str] = {}
_accepted_lock = threading.Lock()


def record_accepted_reaction(session_key: str, emoji: str) -> None:
    """The ``react_to_message`` tool accepted *emoji* on this turn: the reaction is a structured
    outcome, never text the reply carries. An empty emoji retracts, which is no reaction to deliver."""
    with _accepted_lock:
        if emoji and session_key:
            _accepted[session_key] = emoji
        else:
            _accepted.pop(session_key, None)


def take_accepted_reaction(session_key: str | None) -> str | None:
    with _accepted_lock:
        return _accepted.pop(session_key or "", None)


async def react_to_silent_turn(adapter: Any, event: Any, source: Any, agent_result: dict) -> bool:
    """Deliver the turn's accepted reaction to the original message once. A turn whose reaction
    nobody can show stays silent: no emoji text and no marker take its place."""
    emoji = agent_result.get("reaction")
    answers_another_message = bool(agent_result.get("queued_terminal_inbound_id"))
    has_no_one_to_react_to = getattr(event, "internal", False) or not automatic_notices_allowed(source)
    if not emoji or answers_another_message or has_no_one_to_react_to:
        return False
    try:
        if source.platform is Platform.LOCAL:
            sent = True  # the tool already stored it on the conversation's message and painted it live
        else:
            react = getattr(adapter, "react_to_message", None)
            sent = bool(callable(react) and await react(event, emoji))
    except Exception:
        logger.warning("Silent-turn reaction failed on %s", source.platform.value, exc_info=True)
        return False
    if sent:
        event._answered_with_reaction = True
    else:
        logger.info("Silent-turn reaction not sent on %s; the turn stays silent", source.platform.value)
    return sent
