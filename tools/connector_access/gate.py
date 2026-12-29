from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

import hermes_yaml as yaml
from hermes_cli.shared_catalog import hosted_scope
from hermes_constants import get_hermes_home
from tools.connector_access import grants, hosted, record, requests, upgrade
from tools.connector_access.catalog import Connector, State, find, is_gated, slug_of, title, universe
from tools.connector_access.origin import Origin, current_ask, one_sentence, owner_asked_for, said_beside_call
from tools.connector_access.record import AccessUnreadable, BotAccess
from tools.connector_access.requests import Raised

logger = logging.getLogger(__name__)

FIRST_LOOK_SECONDS = 2.0
UNREADABLE = ("{name} was not used: your permission to use it could not be read just now. Nothing was run and nothing "
              "was allowed. Tell the owner that the app permissions could not be read.")
_WAITING = ("{name} is not allowed for you yet, so the call did not run. The owner has a card in Pal to allow or deny it. "
            "Their answer arrives by itself as a new message{where}. Do not repeat the call, ask again or wait: go on "
            "with everything that does not need {name}.")
_ELSEWHERE = " Say nothing about this request in this chat or in your output here."
_DENIED = ("The owner said no to {name} here, so the call did not run and no new card was shown. Work without it. Ask "
           "again only if the owner brings {name} up.")
_FULL = ("{name} is not allowed for you yet, so the call did not run. {limit} requests from you already wait for the "
         "owner, so no card was added. Go on without it.")


class Standing(StrEnum):
    ALLOWED = "allowed"
    WAITING = "waiting"
    DENIED = "denied"
    FULL = "full"
    UNREADABLE = "unreadable"


@dataclass(frozen=True, slots=True)
class Verdict:
    standing: Standing
    message: str = ""


def allowed(slug: str, *, on_hosted: bool = False) -> bool:
    bot = record.bot_of()
    access = record.access_of(grants.bots(), bot)
    if on_hosted and access.hosted_pending and not access.allows(slug):
        access = upgrade.settle_hosted(bot)
    return access.allows(slug)


def held() -> Callable[[str], bool]:
    access = record.access_of(grants.bots(), record.bot_of())
    return lambda slug: access.allows(slug)


def listing() -> list[tuple[Connector, State]]:
    access = record.access_of(grants.bots(), record.bot_of())
    hosted.connected(wait=FIRST_LOOK_SECONDS)
    known = universe()
    others = sorted(access.allowed - {connector.slug for connector in known})
    return [(connector, State.NOT_CONNECTED if not connector.connected
             else State.ALLOWED if access.allows(connector.slug) else State.NEEDS_PERMISSION)
            for connector in (*known, *map(find, others))]


def known(slug: str, bots: Mapping[str, BotAccess]) -> bool:
    return is_gated(slug) or slug in hosted.connected() or any(slug in access.allowed for access in bots.values())


def owner_connected(home: Path, slug: str) -> None:
    grants.set_allowed(record.bot_of(home), slug, True)
    if requests.folder(home).is_dir():
        with requests.locked(home):
            requests.forget_denied(home, slug)


def _message(raised: Raised, name: str, origin: Origin) -> str:
    if raised is Raised.DENIED:
        return _DENIED.format(name=name)
    if raised is Raised.FULL:
        return _FULL.format(name=name, limit=requests.PENDING_LIMIT)
    if origin is Origin.CHAT:
        return _WAITING.format(name=name, where="")
    return _WAITING.format(name=name, where=" in your Bot Chat") + _ELSEWHERE


def ask(slug: str, reason: str, *, asked_directly: bool, on_hosted: bool = False) -> Verdict:
    name = title(slug)
    try:
        if allowed(slug, on_hosted=on_hosted) and (not asked_directly or on_hosted or find(slug).connected):
            return Verdict(Standing.ALLOWED)
        source = current_ask()
        raised = requests.raise_for(
            Path(get_hermes_home()), slug, name, one_sentence(reason), source, hosted=on_hosted, asked_directly=asked_directly,
            owner_asked=owner_asked_for(slug, name))
    except (AccessUnreadable, OSError, ValueError, yaml.YAMLError):
        logger.warning("Connector permission for %s could not be decided; refusing", slug, exc_info=True)
        return Verdict(Standing.UNREADABLE, UNREADABLE.format(name=name))
    return Verdict(Standing(raised.value), _message(raised, name, source.origin))


def _refusal(slug: str, tool: str, *, on_hosted: bool) -> str | None:
    from tui_gateway.connector_details import humanize  # health: allow PLC0415 -- tui_gateway imports tools at load

    reason = said_beside_call() or f"I need {title(slug)} for this step: {humanize(tool, slug)}."
    verdict = ask(slug, reason, asked_directly=False, on_hosted=on_hosted)
    return None if verdict.standing is Standing.ALLOWED else verdict.message


def server_refusal(server: str, tool: str) -> str | None:
    if hosted_scope():
        return None
    slug = slug_of(server)
    try:
        if not is_gated(server):
            return None
    except (OSError, ValueError, yaml.YAMLError):
        logger.warning("The shared connectors could not be read; refusing %s", slug, exc_info=True)
        return UNREADABLE.format(name=title(slug))
    return _refusal(slug, tool, on_hosted=False)


def hosted_refusal(app: str, tool: str) -> str | None:
    return None if hosted_scope() else _refusal(app.lower(), tool, on_hosted=True)
