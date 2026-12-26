from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path

import hermes_yaml as yaml
from hermes_cli.shared_catalog import root_entries, root_home
from tools.connector_access import record
from tools.connector_access.catalog import is_gated, slug_of
from tools.connector_access.record import ROOT_BOT, AccessUnreadable, BotAccess, Bots

logger = logging.getLogger(__name__)

HOSTED_LIST_TIMEOUT_SECONDS = 5.0


def _was_connected(name: str, config: object, servers: Mapping) -> bool:
    from hermes_cli.mcp_accounts import NOT_CONNECTED, account_statuses, connection_state, oauth_slugs  # health: allow PLC0415 -- the account layer imports the MCP client
    from tools.mcp.models import mcp_server_enabled  # health: allow PLC0415 -- same import chain

    if not isinstance(config, Mapping) or not mcp_server_enabled(config):
        return False
    if config.get("auth") != "oauth" and slug_of(name) not in oauth_slugs():
        return True
    return (connection_state(name, config)[0] != NOT_CONNECTED
            or any(account.status != NOT_CONNECTED for account in account_statuses(name, servers)))


def _connected_in(home: Path) -> frozenset[str]:
    from agent.runtime_scope import bind_profile_scope  # health: allow PLC0415 -- agent.runtime_scope imports the tool registry
    from hermes_cli.config_backend import read_config_doc_readonly  # health: allow PLC0415 -- pulls the config stack
    from hermes_cli.shared_catalog import effective_mcp_servers  # health: allow PLC0415 -- read under the bound scope

    try:
        own = read_config_doc_readonly(home / "config.yaml").get("mcp_servers")
    except FileNotFoundError:
        own = {}
    except (ValueError, yaml.YAMLError):
        if home == root_home():
            raise
        logger.warning("Bot %s has an unreadable config; it keeps the shared connectors only", home.name)
        own = {}
    if not own and not root_entries():
        return frozenset()
    with bind_profile_scope(home, hydrate_secrets=False):
        servers = effective_mcp_servers(own)
        return frozenset(slug_of(name) for name, config in servers.items()
                         if is_gated(name) and _was_connected(name, config, servers))


def _existing_homes() -> dict[str, Path]:
    from hermes_cli.profiles import _iter_named_profile_dirs  # health: allow PLC0415 -- profiles imports this package's grants

    return {ROOT_BOT: root_home(), **{home.name: home for home in _iter_named_profile_dirs()}}


def ensure() -> None:
    marker = record.marker_path()
    if marker.is_file():
        return
    with record.exclusive():
        if marker.is_file():
            return
        if not record.record_path().exists():
            try:
                bots = {bot: BotAccess(allowed=_connected_in(home), hosted_pending=True)
                        for bot, home in _existing_homes().items()}
            except (OSError, ValueError, yaml.YAMLError) as exc:
                raise AccessUnreadable(f"the existing connections could not be read ({type(exc).__name__})") from exc
            record.write(bots)
            logger.info("Kept the connected apps of %d existing bot(s) allowed", len(bots))
        marker.touch(mode=0o600)


def connected_hosted_apps() -> frozenset[str]:
    from tools.connectors.gateway.errors import ToolGatewayError  # health: allow PLC0415 -- the hosted stack loads on first use
    from tools.connectors.managed import managed_client  # health: allow PLC0415 -- the hosted stack loads on first use
    from tools.managed_tool_gateway import peek_nous_access_token  # health: allow PLC0415 -- the hosted stack loads on first use

    if not peek_nous_access_token():
        return frozenset()
    try:
        items = managed_client(creates_guest=False).list_connectors(timeout=HOSTED_LIST_TIMEOUT_SECONDS)
    except (ToolGatewayError, OSError) as exc:
        raise AccessUnreadable("the hosted connections could not be read") from exc
    return frozenset(str(item["connector"]).lower() for item in items if item.get("connected") and item.get("enabled", True))


def settle_hosted(bot: str) -> BotAccess:
    access = record.access_of(record.read(), bot)
    if not access.hosted_pending:
        return access
    apps = connected_hosted_apps()

    def change(bots: Bots) -> None:
        current = record.access_of(bots, bot)
        if current.hosted_pending:
            bots[bot] = replace(current, allowed=current.allowed | apps, hosted_pending=False)

    return record.access_of(record.update(change), bot)
