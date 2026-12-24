from __future__ import annotations

import logging
import threading
import uuid
from enum import StrEnum

from gateway.dead_targets import DeadTargetRegistry
from hermes_cli.profiles import get_profile_dir
from hermes_constants import get_default_hermes_root

from .api import MISSING_ACCESS, MISSING_PERMISSIONS
from .default_profile import DEFAULT_BOT

logger = logging.getLogger(__name__)


class RefusalKind(StrEnum):
    REPLY = "discord-reply"
    TYPING = "discord-typing"


def notice_text(kind: RefusalKind, where: str, missing: tuple[str, ...], reply: str) -> str:
    fix = (f"In Discord, give the bot {' and '.join(missing)} in {where}. "
           "A private thread also needs the bot added to it.")
    if kind is RefusalKind.TYPING:
        return f"Discord won't let the bot show that it is typing in {where}, and may refuse replies there too. {fix}"
    return f"Discord refused a reply in {where}, so it was not posted. {fix}\n\nThe reply:\n\n{reply}"


class RefusalLog:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._told: DeadTargetRegistry | None = None

    @property
    def told(self) -> DeadTargetRegistry:
        if self._told is None:
            self._told = DeadTargetRegistry(get_default_hermes_root() / "gateway" / "discord_refused.json")
        return self._told

    @staticmethod
    def covers(exc: BaseException) -> bool:
        return getattr(exc, "status", None) == 403 and getattr(exc, "code", None) in (MISSING_ACCESS, MISSING_PERMISSIONS)

    def reply_accepted(self, channel_id: str) -> None:
        self.told.clear(RefusalKind.REPLY, channel_id)

    def typing_accepted(self, channel_id: str) -> None:
        self.told.clear(RefusalKind.TYPING, channel_id)

    def report_reply(self, bot: str, channel_id: str, where: str, missing: tuple[str, ...], reply: str) -> None:
        self._report(RefusalKind.REPLY, bot, channel_id, notice_text(RefusalKind.REPLY, where, missing, reply))

    def report_typing(self, bot: str, channel_id: str, where: str, missing: tuple[str, ...]) -> None:
        self._report(RefusalKind.TYPING, bot, channel_id, notice_text(RefusalKind.TYPING, where, missing, ""))

    def _report(self, kind: RefusalKind, bot: str, channel_id: str, text: str) -> None:
        from gateway.initiative.chat import bot_chat_id
        from gateway.session_cron import deliver_to_local_chat
        with self._lock:
            if self.told.is_dead(kind, channel_id) or (
                    kind is RefusalKind.TYPING and self.told.is_dead(RefusalKind.REPLY, channel_id)):
                return
            for name in dict.fromkeys((bot, DEFAULT_BOT)):
                home = get_profile_dir(name)
                if (chat_id := bot_chat_id(home)) is None:
                    continue
                error = deliver_to_local_chat(home, chat_id, text, cron_delivery={
                    "job_id": "discord-refused", "execution_id": uuid.uuid4().hex, "name": "Discord permissions",
                    "text": text})
                if error:
                    logger.warning("discord refusal notice not saved; it is sent again on the next refusal")
                else:
                    self.told.mark_dead(kind, channel_id, "refused")
                return
            logger.warning("discord refusal not reported: no Bot Chat to post it in")
