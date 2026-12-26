"""What of a turn's mid-turn text exists at all (``display.interim_assistant_messages``).

A terminal (and the API server) may show the lines a model writes between tool calls. Everywhere else a
turn is its final reply: text beside a tool call is dropped from the row before its first flush, so it is
never stored, shown or sent back to the model, except when it is what the owner is asked to decide on."""

from __future__ import annotations

import logging
from enum import Enum
from typing import Any

from agent.history_commentary import commentary_items, without_flattened_commentary
from agent.redact import redact_sensitive_text
from gateway.response_filters import is_intentional_silence_response, strip_silence_marker_lines
from session_rules.turns import _DB_PERSISTED_MARKER, ASKS_OWNER, drop_stale_api_content, flatten_message_text

logger = logging.getLogger(__name__)

OWNER_TOOLS = frozenset({"clarify", "manage_connections"})
NARRATING_SURFACES = frozenset({"", "cli", "tui", "acp", "api_server", "tool", "oneshot", "subagent"})
_THINKING_BLOCKS = {
    "anthropic_content_blocks": (lambda b: b.get("type") == "text",
                                 lambda b: b.get("type") in ("thinking", "redacted_thinking")),
    "bedrock_content_blocks": (lambda b: "text" in b, lambda b: "reasoningContent" in b),
}


class InterimPolicy(Enum):
    ALL = "all"
    NONE = "none"


_POLICY_BY_TOKEN = {
    **dict.fromkeys(("true", "1", "yes", "on", "raw", "verbose", "all"), InterimPolicy.ALL),
    **dict.fromkeys(("false", "0", "no", "off", "none"), InterimPolicy.NONE),
}


def parse_interim_policy(value: Any) -> InterimPolicy:
    if isinstance(value, InterimPolicy):
        return value
    return _POLICY_BY_TOKEN.get(str(value).strip().lower(), InterimPolicy.NONE)


def surface_narrates(platform: Any) -> bool:
    return not isinstance(platform, str) or platform.strip().lower() in NARRATING_SURFACES


def narration_withheld(agent: Any) -> bool:
    return (getattr(agent, "interim_policy", None) is InterimPolicy.NONE
            or not surface_narrates(getattr(agent, "platform", None)))


def _carries_silence_marker(text: str) -> bool:
    return is_intentional_silence_response(text) or strip_silence_marker_lines(text) != text


def _row_texts(assistant_msg: dict[str, Any]) -> list[str]:
    return [*commentary_items(assistant_msg), flatten_message_text(assistant_msg.get("content"))]


def _calls_owner_tool(assistant_msg: dict[str, Any]) -> bool:
    return any(isinstance(call, dict) and (call.get("function") or {}).get("name") in OWNER_TOOLS
               for call in assistant_msg.get("tool_calls") or ())


def is_owner_question(assistant_msg: dict[str, Any]) -> bool:
    """A row whose own text is what the owner is asked to decide on: it is never dropped or typed hidden."""
    if not (_calls_owner_tool(assistant_msg) or (assistant_msg.get("display_metadata") or {}).get(ASKS_OWNER)):
        return False
    return not any(map(_carries_silence_marker, _row_texts(assistant_msg)))


def _visible_text(agent: Any, assistant_msg: dict[str, Any]) -> str:
    texts = (agent._strip_think_blocks(text).strip() for text in _row_texts(assistant_msg))
    return "\n\n".join(dict.fromkeys(text for text in texts if text))


def withhold_narration(agent: Any, assistant_msg: dict[str, Any]) -> None:
    """Type a text-only row the loop answers with its own nudge hidden: the model still needs the row the
    nudge replies to, the person does not."""
    if narration_withheld(agent) and not assistant_msg.get("display_kind") and _visible_text(agent, assistant_msg):
        assistant_msg["display_kind"] = "hidden"


def _drop_thinking_after_text(assistant_msg: dict[str, Any]) -> None:
    """A thinking signature covers what came before it, so thinking the model wrote after the dropped text
    of the same response would be rejected on replay. The thinking before the text stays valid."""
    for key, (is_text, is_thinking) in _THINKING_BLOCKS.items():
        blocks = assistant_msg.get(key)
        if not isinstance(blocks, list):
            continue
        first_text = next((i for i, b in enumerate(blocks) if isinstance(b, dict) and is_text(b)), len(blocks))
        stale = [b for b in blocks[first_text:] if isinstance(b, dict) and is_thinking(b)]
        if not stale:
            continue
        assistant_msg[key] = [b for b in blocks if b not in stale]
        if details := assistant_msg.get("reasoning_details"):
            assistant_msg["reasoning_details"] = [d for d in details if d not in stale]


def _drop_commentary_reasoning(assistant_msg: dict[str, Any], commentary: list[str]) -> None:
    """Codex commentary is also flattened into the readable reasoning copy."""
    spellings = [*commentary, *map(redact_sensitive_text, commentary)]
    for key in ("reasoning", "reasoning_content"):
        if isinstance(assistant_msg.get(key), str):
            assistant_msg[key] = without_flattened_commentary(assistant_msg[key], spellings)


def drop_commentary(agent: Any, assistant_msg: dict[str, Any]) -> bool:
    """Drop the Codex ``phase=commentary`` items of a row that keeps its own text; True when there were any."""
    commentary = commentary_items(assistant_msg) if narration_withheld(agent) else []
    if not commentary:
        return False
    _drop_commentary_reasoning(assistant_msg, commentary)
    kept = [item for item in assistant_msg["codex_message_items"]
            if not commentary_items({"codex_message_items": [item]})]
    if kept:
        assistant_msg["codex_message_items"] = kept
    else:
        del assistant_msg["codex_message_items"]
    return True


def _drop_text(assistant_msg: dict[str, Any]) -> None:
    analysis = [item for item in assistant_msg.get("codex_message_items") or ()
                if isinstance(item, dict) and str(item.get("phase") or "").strip().lower() == "analysis"]
    _drop_commentary_reasoning(assistant_msg, commentary_items(assistant_msg))
    _drop_thinking_after_text(assistant_msg)
    assistant_msg["content"] = ""
    drop_stale_api_content(assistant_msg)
    if analysis:
        assistant_msg["codex_message_items"] = analysis


def drop_narration(agent: Any, assistant_msg: dict[str, Any], messages: list[dict[str, Any]]) -> None:
    """Drop the text beside a new row's tool calls before the row is stored, shown or sent. The turn keeps
    the last dropped line: it is the reply when the model writes no other, and the context of an approval
    one of these calls raises."""
    agent._dropped_beside_calls = None
    if not narration_withheld(agent) or is_owner_question(assistant_msg):
        return
    if not any(text.strip() for text in _row_texts(assistant_msg)):
        return
    text = _visible_text(agent, assistant_msg)
    _drop_text(assistant_msg)
    if text and not _carries_silence_marker(text):
        agent._last_dropped_text, agent._last_dropped_row = text, assistant_msg
        agent._dropped_beside_calls = (assistant_msg, text, messages)


def show_approval_context(agent: Any) -> None:
    """An approval is about to be asked: the text beside its call is what the owner decides on, so it goes
    back on its row (not yet sent to the model) and out ahead of the card."""
    held, agent._dropped_beside_calls = agent._dropped_beside_calls, None
    if held is None or getattr(agent, "_mute_notification_reply", False) or getattr(agent, "_hold_stream", False):
        return
    row, text, messages = held
    metadata = {**(row.get("display_metadata") or {}), ASKS_OWNER: True}
    if metadata.pop("pending_silence_turn", None):
        metadata.pop("silence_admission_id", None)
        row.pop("display_kind", None)
    row["display_metadata"] = metadata
    row["content"] = text
    if messages:
        drop_stale_api_content(row)
        row.pop(_DB_PERSISTED_MARKER, None)
        agent._db_flush_scan_prefix = None
        if agent._flush_messages_to_session_db(messages) is False:
            logger.warning("approval context could not be stored; it is shown live only")
    agent._emit_interim_assistant_message(row)


def hold_codex_narration(agent: Any, text: str) -> None:
    agent._dropped_beside_calls = ({"role": "assistant"}, text, [])


def drop_codex_narration(agent: Any, turn: Any) -> None:
    """The codex app-server projects a whole turn at once: only its last agentMessage is the reply. A line
    already shown as an approval's context stays."""
    if not narration_withheld(agent):
        return
    rows = turn.projected_messages or []
    final = next((m for m in reversed(rows) if m.get("role") == "assistant" and m.get("content") == turn.final_text), None)
    turn.projected_messages = [
        m for m in rows
        if m is final or m.get("role") != "assistant" or m.get("tool_calls") or not m.get("content")
        or agent._interim_text_was_delivered(m["content"])]


def without_hidden_narration(history: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """*history* as the model reads it: rows stored before narration was dropped at the source kept the text
    beside their calls behind ``display_kind="hidden"``, and a model that reads it back copies the habit."""
    cleaned = []
    for row in history:
        if (row.get("role") == "assistant" and row.get("display_kind") == "hidden" and row.get("tool_calls")
                and not _calls_owner_tool(row) and any(_row_texts(row))):
            row = dict(row)
            _drop_text(row)
        cleaned.append(row)
    return cleaned
