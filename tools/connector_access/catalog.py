from __future__ import annotations

import functools
import re
from dataclasses import dataclass
from enum import StrEnum

from hermes_cli.pal_connectors import ConnectionMethod, PalConnector, load_pal_connectors
from hermes_cli.shared_catalog import is_root_owned, root_entries
from tools.connector_access import hosted
from tools.mcp.models import mcp_server_enabled
from tools.mcp_accounts import registration_name

MAX_CAPABILITIES = 4
_SEPARATORS = re.compile(r"[_\-]+")


class State(StrEnum):
    ALLOWED = "allowed"
    NEEDS_PERMISSION = "needs_permission"
    NOT_CONNECTED = "not_connected"


@dataclass(frozen=True, slots=True)
class Connector:
    slug: str
    name: str
    description: str
    connected: bool


def _signs_in_per_bot(entry: PalConnector) -> bool:
    if entry.method is ConnectionMethod.BOT_APP:
        return True
    return (entry.method in (ConnectionMethod.OAUTH_CLIENT, ConnectionMethod.NONE)
            and entry.mcp_url is None and entry.stdio is None)


@functools.lru_cache(maxsize=1)
def shared_entries() -> dict[str, PalConnector]:
    return {entry.id: entry for entry in load_pal_connectors() if not _signs_in_per_bot(entry)}


def slug_of(server: str) -> str:
    return registration_name(server)


def is_gated(server: str) -> bool:
    return slug_of(server) in shared_entries() or is_root_owned(server)


def title(slug: str) -> str:
    entry = shared_entries().get(slug)
    return entry.name if entry else " ".join(word.capitalize() for word in _SEPARATORS.split(slug) if word)


def _connected_slugs() -> frozenset[str]:
    from tui_gateway.connector_status import service_connections  # health: allow PLC0415 -- tui_gateway imports tools at load

    services = frozenset(service.slug for service in service_connections())
    custom = {name for name, entry in root_entries().items()
              if name not in shared_entries() and isinstance(entry, dict) and mcp_server_enabled(entry)}
    return services & shared_entries().keys() | custom | hosted.connected()


def universe() -> tuple[Connector, ...]:
    connected = _connected_slugs()
    custom = sorted(connected - shared_entries().keys())
    listed = [Connector(entry.id, entry.name, entry.description, entry.id in connected)
              for entry in shared_entries().values()]
    return (*listed, *(Connector(slug, title(slug), "", True) for slug in custom))


def find(slug: str) -> Connector:
    entry = shared_entries().get(slug)
    return Connector(slug, title(slug), entry.description if entry else "", slug in _connected_slugs())


def capabilities(slug: str) -> tuple[str, ...]:
    from tools.mcp_known_tools import known_tools  # health: allow PLC0415 -- reads the live MCP registry
    from tui_gateway.connector_details import humanize  # health: allow PLC0415 -- tui_gateway imports tools at load

    entry = shared_entries().get(slug)
    config = root_entries().get(slug)
    tools = known_tools(slug, config) if isinstance(config, dict) else {}
    lines = [entry.description] if entry else []
    lines += [humanize(tool, slug) for tool in sorted(tools)]
    return tuple(lines[:MAX_CAPABILITIES])
