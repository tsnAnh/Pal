from __future__ import annotations

from collections.abc import Iterator
from typing import Any, Optional

from agent.memory_context import sanitize_context
from agent.message_metadata import typed_ask_text
from session_rules.turns import flatten_message_text


def _semantic_text(content: Any) -> str:
    return flatten_message_text(content) if isinstance(content, (str, list)) else ""


def typed_user_texts(conversation_history: Optional[list[Any]]) -> Iterator[str]:
    """Semantic text of each real user row of *conversation_history*, newest first.
    Flagged scaffolding is skipped first (the canonical view cannot see flags), then the gateway timestamp
    comes off (replay renders one on every user row, scaffolding included) and a /steer row is matched by
    its marker (replay drops its type). A compaction carrier yields the ask it wraps; an image-only turn
    yields ``""``. A multimodal turn's injected context sits in its parts, so its ask is read from the
    ``TYPED_ASK`` stamp; an older row without one has only the memory fence stripped."""
    from agent.context_compressor import user_originated_turn_view
    from agent.conversation_compression_scaffolding import has_scaffolding_flag, is_user_role_scaffolding
    from agent.prompt_builder import STEER_MARKER_OPEN
    from gateway.message_timestamps import strip_leading_message_timestamps

    for message in reversed(conversation_history or []):
        if not isinstance(message, dict) or message.get("role") != "user":
            continue
        if has_scaffolding_flag(message):
            continue
        content = message.get("content")
        if isinstance(content, str) and (clean := strip_leading_message_timestamps(content)[0]) != content:
            message = {**message, "content": clean}
        if flatten_message_text(message.get("content")).lstrip().startswith(STEER_MARKER_OPEN):
            continue
        if not is_user_role_scaffolding(message) and (live_view := user_originated_turn_view(message)) is not None:
            ask = typed_ask_text(message)
            if ask is None:
                ask = _semantic_text(live_view.get("content"))
            yield sanitize_context(strip_leading_message_timestamps(ask)[0]).strip()
