from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from agent.vault_backends import onepassword_connection
from tui_gateway.contracts.connectors import ConnectorCatalogStatus


@dataclass(frozen=True)
class ServiceConnection:
    slug: str
    name: str
    needs_sign_in: bool


def catalog_status(entry, accounts: list[dict], servers: Mapping[str, dict]) -> ConnectorCatalogStatus:
    from hermes_cli import mcp_catalog
    from hermes_cli.mcp_accounts import template_state
    from hermes_cli.pal_connectors import ConnectionMethod
    from tui_gateway.mcp_account_rpc import aggregate_status

    if entry.method is ConnectionMethod.SERVICE_ACCOUNT:
        connection = onepassword_connection.load()
        if connection is None:
            return ConnectorCatalogStatus.not_connected
        return ConnectorCatalogStatus.needs_reconnect if connection.rejected else ConnectorCatalogStatus.connected
    if entry.method is ConnectionMethod.OAUTH_CLIENT:
        from tui_gateway.oauth_client_rpc import oauth_client_status
        status = oauth_client_status(entry, servers)
        aggregate = aggregate_status(accounts) if status is not ConnectorCatalogStatus.needs_setup else None
        return ConnectorCatalogStatus(aggregate) if aggregate else status
    if aggregate := aggregate_status(accounts):
        return ConnectorCatalogStatus(aggregate)
    if not (cfg := servers.get(entry.id)) or not mcp_catalog.server_enabled(cfg):
        return ConnectorCatalogStatus.needs_setup if _needs_public_address(entry) else ConnectorCatalogStatus.not_connected
    return ConnectorCatalogStatus(template_state(entry.id, servers))


def _needs_public_address(entry) -> bool:
    from hermes_constants import get_hermes_home
    from tools.connectors.gateway_client_id import public_base
    return entry.cimd and public_base(get_hermes_home()) is None


def service_connections() -> tuple[ServiceConnection, ...]:
    from hermes_cli.mcp_catalog import installed_servers
    from hermes_cli.pal_connectors import ConnectionMethod, load_pal_connectors
    from tui_gateway.mcp_account_rpc import account_rows

    servers, found = installed_servers(), []
    for entry in load_pal_connectors():
        if entry.method is ConnectionMethod.SERVICE_ACCOUNT and not onepassword_connection.bot_may_use_connection():
            continue
        status = catalog_status(entry, account_rows(entry.id, servers) if entry.multi_account else [], servers)
        if status in (ConnectorCatalogStatus.connected, ConnectorCatalogStatus.needs_reconnect):
            found.append(ServiceConnection(entry.id, entry.name, status is ConnectorCatalogStatus.needs_reconnect))
    return tuple(sorted(found, key=lambda service: service.slug))
