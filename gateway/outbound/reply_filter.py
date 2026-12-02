"""The one filter every outbound text goes through before a platform sees it.

Steer wrappers a model replays are reduced to the owner's words, and on an external chat the internal
notices nobody asked for (busy acks, the ``/new`` tip) are dropped, so a turn reads as one short reply.
``BasePlatformAdapter`` applies it to every adapter ``send``; the standalone sender applies it to cron,
``hermes send`` and kanban deliveries.
"""

from __future__ import annotations

import functools
import re
from typing import Any

from agent.i18n import t
from session_rules.turns import strip_steer_wrappers

_SLOT = "\x00"
_BUSY_ACK_HEADS = (
    "steered_subagents_head", "steered_head", "redirected_head", "subagent_working_head",
    "compressing_head", "queued_head", "interrupting_head",
)


def _is_busy_ack(text: str) -> bool:
    body = text.lstrip()
    if any(body.startswith(t(f"gateway.busy.{head}")) for head in _BUSY_ACK_HEADS):
        return True
    before, _, after = t("gateway.busy.drain_queued", action=_SLOT).partition(_SLOT)
    return body.startswith(before) and body.rstrip().endswith(after)


def _without_tip(text: str) -> str:
    prefix = t("gateway.reset.tip", tip=_SLOT).partition(_SLOT)[0]
    return re.sub(rf"{re.escape(prefix)}.*\Z", "", text, flags=re.DOTALL).rstrip() if prefix.strip() in text else text


def _busy_acks_allowed(platform: Any) -> bool:
    from gateway.display_config import busy_ack_enabled
    from gateway.run import _load_gateway_config
    return busy_ack_enabled(_load_gateway_config(), platform)


def clean_outbound_text(text: str, platform: Any) -> str | None:
    """The text to deliver, or ``None`` when it is an internal notice the platform must not see."""
    from gateway.display_config import is_external_chat

    cleaned = strip_steer_wrappers(text)
    if not is_external_chat(platform):
        return cleaned
    if _is_busy_ack(cleaned) and not _busy_acks_allowed(platform):
        return None
    return _without_tip(cleaned)


def through_outbound_filter(send):
    """``send`` with every outbound text first run through :func:`clean_outbound_text`."""
    if getattr(send, "_outbound_filtered", False):
        return send

    @functools.wraps(send)
    async def filtered(self, *args, **kwargs):
        platform = getattr(self, "platform", None)
        if len(args) > 1 and isinstance(args[1], str):
            content = clean_outbound_text(args[1], platform)
            args = (args[0], content, *args[2:])
        elif isinstance(kwargs.get("content"), str):
            content = kwargs["content"] = clean_outbound_text(kwargs["content"], platform)
        else:
            return await send(self, *args, **kwargs)
        if content is None:
            from gateway.platforms.base import SendResult
            return SendResult(success=True)
        return await send(self, *args, **kwargs)

    filtered._outbound_filtered = True
    return filtered
