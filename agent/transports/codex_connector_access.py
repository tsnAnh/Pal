from __future__ import annotations

import logging
import os
import re
import tomllib
from pathlib import Path

import hermes_yaml as yaml
from tools.connector_access.catalog import is_gated, slug_of
from tools.connector_access.gate import allowed
from tools.connector_access.record import AccessUnreadable

logger = logging.getLogger(__name__)

_BARE_KEY = re.compile(r"[A-Za-z0-9_-]+")


def _blocked(name: str) -> bool:
    try:
        return is_gated(name) and not allowed(slug_of(name))
    except (AccessUnreadable, OSError, ValueError, yaml.YAMLError):
        logger.warning("Connector permission for %s could not be read; keeping it off for codex", name, exc_info=True)
        return True


def disabled_server_args(codex_home: str | None) -> list[str]:
    home = Path(codex_home or os.getenv("CODEX_HOME", "").strip() or Path.home() / ".codex").expanduser()
    try:
        servers = tomllib.loads((home / "config.toml").read_text(encoding="utf-8-sig")).get("mcp_servers")
    except (OSError, ValueError):
        return []
    names = [name for name in servers if _BARE_KEY.fullmatch(name)] if isinstance(servers, dict) else []
    return [arg for name in names if _blocked(name) for arg in ("-c", f"mcp_servers.{name}.enabled=false")]
