"""What of a turn's mid-turn text reaches the person (``display.interim_assistant_messages``).

Delivery and display only: the rows the model reads keep their text, a withheld one is typed
``display_kind="hidden"`` so no history load paints it."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any

from agent.history_commentary import commentary_items
from agent.subagents.registry import session_has_background_work
from gateway.response_filters import is_intentional_silence_response, strip_silence_marker_lines
from session_rules.turns import flatten_message_text


OPENING_METADATA_KEY = "interim_opening"
OWNER_TOOLS = frozenset({"clarify", "manage_connections"})


class InterimPolicy(Enum):
    ALL = "all"
    FIRST = "first"
    NONE = "none"


_POLICY_BY_TOKEN = {
    **dict.fromkeys(("true", "1", "yes", "on", "raw", "verbose", "all"), InterimPolicy.ALL),
    **dict.fromkeys(("false", "0", "no", "off", "none"), InterimPolicy.NONE),
    "first": InterimPolicy.FIRST,
}


def parse_interim_policy(value: Any) -> InterimPolicy | None:
    if isinstance(value, InterimPolicy):
        return value
    return _POLICY_BY_TOKEN.get(str(value).strip().lower())


@dataclass(frozen=True, slots=True)
class InterimDelivery:
    policy: InterimPolicy = InterimPolicy.ALL
    owner_turn: bool = True


def narration_withheld(agent: Any) -> bool:
    delivery = getattr(agent, "interim_delivery", None)
    return isinstance(delivery, InterimDelivery) and delivery.policy is not InterimPolicy.ALL


def _carries_silence_marker(text: str) -> bool:
    return is_intentional_silence_response(text) or strip_silence_marker_lines(text) != text


def is_owner_question(assistant_msg: dict[str, Any]) -> bool:
    """A row whose own text is what the owner is asked to decide on: no presentation hold may type it hidden."""
    if not any(isinstance(call, dict) and (call.get("function") or {}).get("name") in OWNER_TOOLS
               for call in assistant_msg.get("tool_calls") or ()):
        return False
    texts = [*commentary_items(assistant_msg), flatten_message_text(assistant_msg.get("content"))]
    return not any(map(_carries_silence_marker, texts))


def _has_visible_text(agent: Any, assistant_msg: dict[str, Any]) -> bool:
    texts = [*commentary_items(assistant_msg), flatten_message_text(assistant_msg.get("content"))]
    return any(agent._strip_think_blocks(text).strip() for text in texts)


def withhold_narration(agent: Any, assistant_msg: dict[str, Any]) -> None:
    if not narration_withheld(agent) or assistant_msg.get("display_kind") or is_owner_question(assistant_msg):
        return
    if _has_visible_text(agent, assistant_msg):
        assistant_msg["display_kind"] = "hidden"


def _mark_opening(agent: Any, assistant_msg: dict[str, Any]) -> None:
    """History keeps the opening as its own bubble instead of folding it into the turn's final."""
    if _has_visible_text(agent, assistant_msg):
        assistant_msg["display_metadata"] = {**(assistant_msg.get("display_metadata") or {}), OPENING_METADATA_KEY: True}


def take_opening(agent: Any) -> bool:
    """Spend the turn's one opening on the response at hand; True when it may be shown."""
    unspent, agent._interim_opening_open = getattr(agent, "_interim_opening_open", True), False
    delivery = agent.interim_delivery
    return (unspent and delivery.policy is InterimPolicy.FIRST and delivery.owner_turn
            and not session_has_background_work(agent))


def stage_narration(agent: Any, assistant_msg: dict[str, Any]) -> None:
    """Type a tool-call row before its first flush: hidden unless it is the turn's opening."""
    if not narration_withheld(agent):
        return
    if take_opening(agent):
        _mark_opening(agent, assistant_msg)
    else:
        withhold_narration(agent, assistant_msg)


def withhold_codex_narration(agent: Any, rows: list[dict[str, Any]], final_row: dict[str, Any] | None) -> None:
    """The codex app-server projects a whole turn at once: the first agentMessage was the opening."""
    if not narration_withheld(agent):
        return
    delivery = agent.interim_delivery
    opening = rows[0] if rows and delivery.policy is InterimPolicy.FIRST and delivery.owner_turn else None
    for row in rows:
        if row is final_row:
            continue
        if row is opening:
            _mark_opening(agent, row)
        else:
            withhold_narration(agent, row)
