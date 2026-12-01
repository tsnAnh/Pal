from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)


class DiscordPendingAccessMixin:
    _pending_access: Any = None

    def _note_stranger(self, message: Any, *, is_dm: bool) -> None:
        """Record who an unlisted sender is (never what they wrote) when they addressed the bot, so the owner can
        allow them from Pal. Silent toward the sender, and a failure here must never change how the message is dropped."""
        if not (is_dm or self._self_is_explicitly_mentioned(message)):
            return
        author = message.author
        try:
            if self._pending_access is None:
                from gateway.chat_discord.pending import PendingAccess
                self._pending_access = PendingAccess()
            self._pending_access.record(
                str(author.id), getattr(author, "display_name", None) or getattr(author, "name", "") or "",
                str(message.channel.id))
        except Exception as exc:  # health: allow BLE001 -- the sender's name is untrusted text, so only the exception type is logged
            logger.warning("[%s] could not note an unlisted sender (%s)", self.name, type(exc).__name__)
