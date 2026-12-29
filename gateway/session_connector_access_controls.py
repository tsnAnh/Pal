from __future__ import annotations

import asyncio
import logging
from functools import partial
from pathlib import Path

from gateway.session_legacy_bridge import administers_install
from persistence.core.errors import AuthorityRefusal

logger = logging.getLogger(__name__)

UNREADABLE = "connector_access_unreadable"

_CONNECTS = {
    "mcp.servers.add": lambda params: [params["name"]],
    "mcp.servers.oauth.start": lambda params: [params["name"]],
    "mcp.servers.set_api_key": lambda params: [params["name"]],
    "connectors.oauth_client.connect": lambda params: [params["slug"]],
    "connectors.discord.save": lambda params: ["discord"],
    "connectors.google_ads.save": lambda params: ["google-ads"],
    "auth.submit_oauth_tokens": lambda params: [params["service"].split(":")[1]],
}


def _settings(connection) -> None:
    if "session:control" not in connection.actor.capabilities or not administers_install(connection):
        raise AuthorityRefusal("permission_denied")


def _roster() -> dict[str, tuple[str, Path]]:
    from hermes_cli.profiles import _iter_named_profile_dirs, read_profile_meta
    from hermes_cli.shared_catalog import root_home
    homes = {"default": root_home(), **{home.name: home for home in _iter_named_profile_dirs()}}
    named = {}
    for bot, home in homes.items():
        meta = read_profile_meta(home)
        named[bot] = (meta["bot_title"] or meta["display_name"] or bot, home)
    return named


def _change(change, *args) -> dict:
    from tools.connector_access import AccessUnreadable
    try:
        return change(*args)
    except AccessUnreadable as exc:
        raise AuthorityRefusal(UNREADABLE) from exc


def _permissions():
    from tools.connector_access import AccessUnreadable, grants
    try:
        return grants.bots()
    except AccessUnreadable:
        logger.warning("The connector permissions could not be read for the settings page", exc_info=True)
        return None


def _connected() -> frozenset[str]:
    from tools.connector_access import catalog, hosted
    hosted.connected(wait=hosted.LIST_TIMEOUT_SECONDS, fresh=True)
    return frozenset(connector.slug for connector in catalog.universe() if connector.connected)


def _bot_rows() -> dict:
    from tools.connector_access import BotAccess
    found, connected = _permissions(), _connected()
    rows = []
    for bot, (name, _home) in _roster().items():
        access = (found or {}).get(bot, BotAccess())
        rows.append({"bot": bot, "name": name, "all_apps": access.all_apps,
                     "allowed_count": sum(access.allows(slug) for slug in connected), "connected_count": len(connected)})
    return {"readable": found is not None, "bots": rows}


def _connector_rows(slug: str) -> dict:
    from tools.connector_access import BotAccess, catalog
    found, connected = _permissions(), _connected()
    rows = []
    for bot, (name, _home) in _roster().items():
        access = (found or {}).get(bot, BotAccess())
        rows.append({"bot": bot, "name": name, "allowed": access.allows(slug), "all_apps": access.all_apps})
    return {"readable": found is not None, "connector": slug, "name": catalog.title(slug), "connected": slug in connected,
            "bots": rows}


def _known_bot(bot: str) -> Path:
    found = _roster().get(bot)
    if found is None:
        raise AuthorityRefusal("invalid_params", field="bot")
    return found[1]


def _set_all(bot: str, on: bool) -> dict:
    from tools.connector_access import grants
    _known_bot(bot)
    grants.set_all_apps(bot, on)
    logger.info("The owner turned all apps %s for bot %s", "on" if on else "off", bot)
    return next(row for row in _bot_rows()["bots"] if row["bot"] == bot)


def _known_connector(slug: str, bots: dict | None) -> None:
    from tools.connector_access import known
    if not known(slug, bots or {}):
        raise AuthorityRefusal("invalid_params", field="connector")


def _get_one(slug: str) -> dict:
    rows = _connector_rows(slug)
    _known_connector(slug, _permissions())
    return rows


def _set_one(slug: str, bot: str, allowed: bool) -> dict:
    from agent.runtime_scope import bind_profile_scope
    from tools.connector_access import grants, owner_connected, upgrade
    home, connected = _known_bot(bot), _connected()
    found = _permissions()
    _known_connector(slug, found)
    if allowed:
        owner_connected(home, slug)
    else:
        if bot in (found or {}) and found[bot].hosted_pending:
            with bind_profile_scope(home):
                upgrade.settle_hosted(bot)
        grants.set_allowed(bot, slug, False, connected=connected)
    logger.info("The owner turned %s %s for bot %s", slug, "on" if allowed else "off", bot)
    return _connector_rows(slug)


async def bots(connection, _ref, params):
    _settings(connection)
    return await asyncio.to_thread(_bot_rows)


async def set_all(connection, _ref, params):
    _settings(connection)
    return await asyncio.to_thread(_change, _set_all, params["bot"], params["all_apps"])


async def get(connection, _ref, params):
    _settings(connection)
    return await asyncio.to_thread(_get_one, params["connector"])


async def set_(connection, _ref, params):
    _settings(connection)
    return await asyncio.to_thread(_change, _set_one, params["connector"], params["bot"], params["allowed"])


async def answer(connection, ref, params):
    from gateway import connector_requests
    from tools.connector_access import AccessUnreadable
    from tools.send_rules import turn_order
    authority, actor = connection.authority, connection.actor
    authority.authorize(actor, ref, "session:respond")
    live = authority.sessions[ref.session_id]
    with live.event_stream.lock:
        if actor not in live.subscribers.values():
            raise AuthorityRefusal("permission_denied")
        turn_order.void(live)
    try:
        status = connector_requests.answer(
            authority, ref.session_id, params["prompt_id"], connector_requests.Decision(params["decision"]))
    except AccessUnreadable as exc:
        raise AuthorityRefusal(UNREADABLE) from exc
    return {"status": status.value}


async def allow_connected(connection, method, params, result) -> None:
    names = _CONNECTS.get(method)
    if names is None or result.get("ok") is False:
        return
    from tools.connector_access import AccessUnreadable, catalog, owner_connected
    home = Path(connection.authority.profile_id)
    for slug in names(params):
        try:
            await asyncio.to_thread(owner_connected, home, catalog.slug_of(slug.lower()))
        except (AccessUnreadable, OSError):
            logger.warning("Connecting %s could not be recorded as allowed for its bot", slug, exc_info=True)


def handlers(connection):
    return {"connectors.access.bots": partial(bots, connection),
            "connectors.access.bots.set_all": partial(set_all, connection),
            "connectors.access.get": partial(get, connection),
            "connectors.access.set": partial(set_, connection),
            "connectors.access.answer": partial(answer, connection)}
