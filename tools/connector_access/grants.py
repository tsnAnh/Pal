from __future__ import annotations

import logging
from dataclasses import replace

from tools.connector_access import record, upgrade
from tools.connector_access.record import AccessUnreadable, Bots, access_of

logger = logging.getLogger(__name__)


def bots() -> Bots:
    upgrade.ensure()
    return record.read()


def set_all_apps(bot: str, on: bool) -> None:
    upgrade.ensure()
    record.owner_update(lambda rows: rows.__setitem__(bot, replace(access_of(rows, bot), all_apps=on)))


def set_allowed(bot: str, slug: str, allowed: bool, *, connected: frozenset[str] = frozenset()) -> None:
    def change(rows: Bots) -> None:
        access = access_of(rows, bot)
        if allowed:
            rows[bot] = replace(access, allowed=access.allowed | {slug})
            return
        kept = access.allowed | connected if access.all_apps else access.allowed
        rows[bot] = replace(access, all_apps=False, allowed=kept - {slug})

    upgrade.ensure()
    record.owner_update(change)


def start_bot(bot: str) -> None:
    try:
        upgrade.ensure()
    except AccessUnreadable:
        logger.warning("The connector permissions could not be prepared for a new bot", exc_info=True)
    forget_bot(bot)


def rename_bot(old: str, new: str) -> None:
    def change(rows: Bots) -> None:
        moved = rows.pop(old, None)
        rows.pop(new, None)
        if moved is not None:
            rows[new] = moved

    _follow_profile(change)


def forget_bot(bot: str) -> None:
    _follow_profile(lambda rows: rows.pop(bot, None) and None)


def _follow_profile(change) -> None:
    if not record.record_path().exists():
        return
    try:
        record.update(change)
    except AccessUnreadable:
        logger.warning("The connector permissions did not follow a profile change", exc_info=True)
