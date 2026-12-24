from __future__ import annotations

import asyncio
import logging
import os
from typing import Any

from gateway.platforms.base import SendResult

logger = logging.getLogger("plugins.platforms.discord.adapter")


def _needed(in_thread: bool) -> tuple[tuple[str, str], ...]:
    send = ("send_messages_in_threads", "Send Messages in Threads") if in_thread else ("send_messages", "Send Messages")
    return ("view_channel", "View Channel"), send


class DiscordRefusalMixin:
    def _is_access_refusal(self, exc: BaseException) -> bool:
        return self._bots().refusals.covers(exc)

    def _missing_post_permissions(self, channel: Any) -> tuple[str, ...]:
        me = getattr(getattr(channel, "guild", None), "me", None)
        permissions_for = getattr(channel, "permissions_for", None)
        if me is None or permissions_for is None:
            return ()
        try:
            granted = permissions_for(me)
        except Exception as exc:  # health: allow BLE001 -- an uncached parent leaves the permissions unknown, not missing
            logger.debug("discord permissions unreadable (%s)", type(exc).__name__)
            return ()
        in_thread = bool(self._get_parent_channel_id(channel))
        return tuple(label for attr, label in _needed(in_thread) if not getattr(granted, attr, True))

    def _known_channel(self, chat_id: str) -> Any:
        try:
            return self._client.get_channel(int(chat_id))
        except (AttributeError, TypeError, ValueError):
            return None

    def _refusal_channel_id(self, channel: Any, chat_id: str) -> str:
        parent_id = self._get_parent_channel_id(channel) if channel is not None else None
        return str(parent_id or getattr(channel, "id", None) or chat_id)

    def _reply_accepted(self, channel: Any) -> None:
        self._bots().refusals.reply_accepted(self._refusal_channel_id(channel, ""))

    def _typing_accepted(self, chat_id: str) -> None:
        self._bots().refusals.typing_accepted(self._refusal_channel_id(self._known_channel(chat_id), chat_id))

    async def _refused_reply(
        self, exc: BaseException, chat_id: str, channel: Any, content: str, metadata: dict[str, Any] | None,
    ) -> SendResult:
        logger.warning("[%s] Discord refused a send to %s (code %s)", self.name, chat_id, getattr(exc, "code", None))
        if (metadata or {}).get("notify"):
            await self._report_refusal(str(chat_id), channel, content)
        return SendResult(success=False, error=str(exc), error_kind="forbidden")

    async def _refused_file(
        self, exc: BaseException, chat_id: str, path: str, caption: str | None, file_name: str | None,
        metadata: dict[str, Any] | None,
    ) -> SendResult:
        content = "\n".join(part for part in (caption, f"File: {file_name or os.path.basename(path)}") if part)
        return await self._refused_reply(exc, chat_id, None, content, metadata)

    async def _refused_typing(self, exc: BaseException, chat_id: str) -> None:
        self._typing_refused.add(chat_id)
        logger.warning("[%s] Discord refused the typing indicator for %s (code %s)", self.name, chat_id,
                       getattr(exc, "code", None))
        if self._is_access_refusal(exc):
            await self._report_refusal(str(chat_id), None, None)

    async def _report_refusal(self, chat_id: str, channel: Any, reply: str | None) -> None:
        try:
            channel = channel or self._known_channel(chat_id)
            parent_id = self._get_parent_channel_id(channel) if channel is not None else None
            guild_id = getattr(getattr(channel, "guild", None), "id", None)
            name = getattr(getattr(channel, "parent", None), "name", None) or getattr(channel, "name", None)
            missing = self._missing_post_permissions(channel) or tuple(label for _, label in _needed(bool(parent_id)))
            bot = await asyncio.to_thread(self._bots().answering_bot, chat_id, parent_id,
                                          None if guild_id is None else str(guild_id))
            refusals = self._bots().refusals
            channel_id = self._refusal_channel_id(channel, chat_id)
            where = f"#{name}" if name else "a Discord channel"
            if reply is None:
                await asyncio.to_thread(refusals.report_typing, bot, channel_id, where, missing)
            else:
                await asyncio.to_thread(refusals.report_reply, bot, channel_id, where, missing, reply)
        except Exception as exc:  # health: allow BLE001 -- a failed notice must not replace the send result
            logger.warning("discord refusal not reported to the owner (%s)", type(exc).__name__)
