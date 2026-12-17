from __future__ import annotations

import hashlib
import logging
import re
import threading
import uuid
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Literal

from bots.dm_delivery import _LOCAL_TARGET_RE
from tools.message_agent_tool import FAN_OUT_MAX

logger = logging.getLogger(__name__)

MentionStatus = Literal["delivered", "offline", "failed"]

_OFFLINE_REASONS = frozenset({"runtime_unavailable", "runtime_offline"})
_SETTLING_LOCK = threading.Lock()
_SETTLING: set[tuple[str, str]] = set()


class InvalidMentions(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class Mentions:
    bots: tuple[str, ...]

    @classmethod
    def parse(cls, raw: object, *, self_id: str) -> Mentions:
        if raw is None:
            return cls(())
        if not isinstance(raw, list):
            raise InvalidMentions("mentions: must be a list of bot ids")
        bots: dict[str, None] = {}
        for item in raw:
            if not isinstance(item, str) or not _LOCAL_TARGET_RE.match(item):
                raise InvalidMentions("mentions: every entry must be a bot id")
            if item != self_id:
                bots.setdefault(item)
        if len(bots) > FAN_OUT_MAX:
            raise InvalidMentions(f"mentions: at most {FAN_OUT_MAX} distinct bots per message")
        return cls(tuple(bots))


@dataclass(frozen=True, slots=True)
class MentionResult:
    bot: str
    status: MentionStatus

    def wire(self) -> dict[str, str]:
        return {"bot": self.bot, "status": self.status}


def delivery_id(submission_id: str | None, bot: str) -> str:
    if not submission_id:
        return uuid.uuid4().hex
    return hashlib.sha256(f"mention\0{submission_id}\0{bot}".encode()).hexdigest()


def self_bot_id(home: Path) -> str:
    from bots.roster_probe import _profile_name

    return _profile_name(home)


def deliver_all(home: Path, mentions: Mentions, text: object, *, session_id: str | None,
                submission_id: str | None) -> list[MentionResult]:
    if not mentions.bots:
        return []
    if not isinstance(text, str) or not text.strip():
        return [MentionResult(bot, "failed") for bot in mentions.bots]
    with ThreadPoolExecutor(max_workers=len(mentions.bots), thread_name_prefix="prompt-mention") as pool:
        futures = [pool.submit(_deliver_one, home, bot, text, session_id, delivery_id(submission_id, bot))
                   for bot in mentions.bots]
        return [MentionResult(bot, future.result()) for bot, future in zip(mentions.bots, futures)]


def _deliver_one(home: Path, bot: str, text: str, session_id: str | None, pinned_id: str) -> MentionStatus:
    try:
        return _send(home, bot, text, session_id, pinned_id)
    except Exception:
        logger.warning("mention delivery to %s failed", bot, exc_info=True)
        return "failed"


def _send(home: Path, bot: str, text: str, session_id: str | None, pinned_id: str) -> MentionStatus:
    import json

    from tools.bot_dm_wire import BOT_REPLY_RULE, format_sender_stamp
    from bots.dm_delivery import Sender, _dispatch
    from bots.roster_probe import _display_name, _handle, _hermes_root, _profile_name, _roster, is_bot_mode_managed

    if not is_bot_mode_managed(home):
        return "failed"
    root, me = _hermes_root(home), _profile_name(home)
    roster_homes = dict(_roster(root))
    if bot == me or bot not in roster_homes:
        return "failed"
    names = list(roster_homes)
    sender = Sender(home=str(home), root=root, me=me, roster_homes=roster_homes, peers=[],
                    teammates=[_handle(name, names) for name in names if name != me], task_id=None,
                    agent=SimpleNamespace(session_id=session_id), body=text)
    stamp = format_sender_stamp(_display_name(me, roster_homes.get(me, home), names), _handle(me, names), "")
    ack = json.loads(_dispatch(bot, f"{stamp}{text}\n\n{BOT_REPLY_RULE}", sender, wake="none", delivery_id=pinned_id))
    if ack.get("error"):
        return "offline" if ack.get("reason") in _OFFLINE_REASONS else "failed"
    _settle_in_background(Path(roster_homes[bot]).resolve(), str(ack.get("delivery_id") or pinned_id), home)
    return "delivered"


def _settle_in_background(target_home: Path, delivery: str, ledger_home: Path) -> None:
    key = (str(target_home), delivery)
    with _SETTLING_LOCK:
        if key in _SETTLING:
            return
        _SETTLING.add(key)

    def wait() -> None:
        from bots.dm_delivery import live_delivery_outcome

        try:
            live_delivery_outcome(str(target_home), delivery, ledger_home=ledger_home)
        except Exception:
            logger.warning("waiting for mention delivery %s failed", delivery, exc_info=True)
        finally:
            with _SETTLING_LOCK:
                _SETTLING.discard(key)

    threading.Thread(target=wait, daemon=True, name=f"prompt-mention-wait-{delivery[:8]}").start()


def wire(results: Sequence[MentionResult]) -> list[dict[str, str]]:
    return [result.wire() for result in results]
