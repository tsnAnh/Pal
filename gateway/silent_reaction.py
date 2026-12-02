from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from gateway.bot_peer_notices import automatic_notices_allowed
from gateway.config import Platform
from gateway.response_filters import silence_reaction

logger = logging.getLogger(__name__)


async def react_to_silent_turn(adapter: Any, event: Any, source: Any, agent_result: dict) -> bool:
    emoji = silence_reaction(agent_result.get("final_response"))
    answers_another_message = bool(agent_result.get("queued_terminal_inbound_id"))
    has_no_one_to_react_to = getattr(event, "internal", False) or not automatic_notices_allowed(source)
    if emoji is None or answers_another_message or has_no_one_to_react_to:
        return False
    try:
        if source.platform is Platform.LOCAL:
            sent = await asyncio.to_thread(_react_in_conversation, emoji)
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


def _react_in_conversation(emoji: str) -> bool:
    from tools.react_to_message_tool import react_to_message_tool
    return json.loads(react_to_message_tool(emoji)).get("success") is True
