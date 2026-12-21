"""The one filter every outbound text goes through before a platform sees it.

Steer wrappers a model replays are reduced to the owner's words, and on an external chat the internal
notices nobody asked for (busy acks, the ``/new`` tip) are dropped, so a turn reads as one short reply.
``BasePlatformAdapter`` applies it to every text-carrying egress method of every adapter (send, edits,
draft frames, relay sends, media captions); the standalone sender applies it to cron, ``hermes send`` and
kanban deliveries.
"""

from __future__ import annotations

import functools
import inspect
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from agent.i18n import t
from agent.prompt_builder import CONTROL_FRAME_OPENERS
from gateway.display_config import chat_display_overrides, is_external_chat, is_slack_chat, with_display_overrides
from session_rules.turns import strip_steer_wrappers
from tools.bot_mode_drafts import profile_is_bot_managed

_SLOT = "\x00"
_BUSY_ACK_HEADS = (
    "steered_subagents_head", "steered_head", "redirected_head", "subagent_working_head",
    "compressing_head", "queued_head", "interrupting_head",
)
_PAL_INTERNAL = re.compile(
    r"(?m)^[ \t]*\[(?:" + "|".join(map(re.escape, CONTROL_FRAME_OPENERS)) + r")"
    r"|\b(?:Pal|t_[0-9a-f]{8})\b|(?i:\bpal://)"
)
_PARAGRAPH_BREAK = re.compile(r"\r?\n[ \t]*\r?\n")


def pal_internal_marker(
    text: str, profile_home: Path | None = None, *, platform: object = None,
) -> re.Match[str] | None:
    """Find private metadata before text leaves any Slack profile or a managed bot."""
    match = _PAL_INTERNAL.search(text)
    return match if match is not None and (is_slack_chat(platform) or profile_is_bot_managed(profile_home)) else None


def _is_busy_ack(text: str) -> bool:
    body = text.lstrip()
    if any(body.startswith(t(f"gateway.busy.{head}")) for head in _BUSY_ACK_HEADS):
        return True
    before, _, after = t("gateway.busy.drain_queued", action=_SLOT).partition(_SLOT)
    return body.startswith(before) and body.rstrip().endswith(after)


def _without_tip(text: str) -> str:
    prefix = t("gateway.reset.tip", tip=_SLOT).partition(_SLOT)[0]
    return re.sub(rf"{re.escape(prefix)}.*\Z", "", text, flags=re.DOTALL).rstrip() if prefix.strip() in text else text


def _busy_acks_allowed(platform: Any, display_overrides: Mapping[str, Any]) -> bool:
    from gateway.display_config import busy_ack_enabled
    from gateway.run import _load_gateway_config
    return busy_ack_enabled(with_display_overrides(_load_gateway_config(), platform, display_overrides), platform)


def clean_outbound_text(text: str, platform: Any, display_overrides: Mapping[str, Any] | None = None) -> str | None:
    """The text to deliver, or ``None`` when it is an internal notice the platform must not see."""
    cleaned = strip_steer_wrappers(text)
    if not is_external_chat(platform):
        return cleaned
    if _is_busy_ack(cleaned) and not _busy_acks_allowed(platform, display_overrides or {}):
        return None
    cleaned = _without_tip(cleaned)
    if (match := pal_internal_marker(cleaned, platform=platform)) is not None:
        # A copied record can span paragraphs. Keep the reply before it, not any of its tail.
        end = 0
        for boundary in _PARAGRAPH_BREAK.finditer(cleaned, 0, match.start()):
            end = boundary.start()
        return cleaned[:end].rstrip() or None
    return cleaned


def _bound_text(signature: inspect.Signature, owner: Any, args: tuple, kwargs: dict, param: str):
    try:
        bound = signature.bind(owner, *args, **kwargs)
    except TypeError:
        return None
    return bound if isinstance(bound.arguments.get(param), str) else None


def _chat_overrides(adapter: Any, arguments: Mapping[str, Any]) -> Mapping[str, Any]:
    metadata = arguments.get("metadata")
    thread_id = metadata.get("thread_id") if isinstance(metadata, Mapping) else None
    return chat_display_overrides(adapter, arguments.get("chat_id"), thread_id)


def through_outbound_filter(method, param: str = "content"):
    """*method* with its text parameter *param* first run through :func:`clean_outbound_text`.

    A dropped notice makes a ``content`` call a successful no-op and blanks a ``caption``."""
    if getattr(method, "_outbound_filtered", False):
        return method
    signature = inspect.signature(method)

    @functools.wraps(method)
    async def filtered(self, *args, **kwargs):
        bound = _bound_text(signature, self, args, kwargs, param)
        if bound is None:
            return await method(self, *args, **kwargs)
        platform = bound.arguments.get("logical_platform") or getattr(self, "platform", None)
        cleaned = clean_outbound_text(bound.arguments[param], platform, _chat_overrides(self, bound.arguments))
        if cleaned is None and param == "content":
            from gateway.platforms.base import SendResult
            return SendResult(success=True)
        bound.arguments[param] = cleaned
        return await method(*bound.args, **bound.kwargs)

    filtered._outbound_filtered = True
    return filtered


OUTBOUND_TEXT_PARAMS = {
    "send": "content", "edit_message": "content", "send_draft": "content", "send_for_platform": "content",
    "send_image": "caption", "send_image_file": "caption", "send_animation": "caption",
    "send_voice": "caption", "send_video": "caption", "send_document": "caption",
}


def filter_outbound_methods(cls: type) -> None:
    """Wrap every text-carrying egress method *cls* itself defines, so no delivery door skips the filter."""
    for name, param in OUTBOUND_TEXT_PARAMS.items():
        method = cls.__dict__.get(name)
        if inspect.iscoroutinefunction(method):
            setattr(cls, name, through_outbound_filter(method, param))
