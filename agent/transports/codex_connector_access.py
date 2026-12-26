from __future__ import annotations

import logging
import os
import tomllib
from pathlib import Path

import hermes_yaml as yaml
from hermes_cli.codex_runtime_plugin_migration import _escape_toml_string
from tools.connector_access.catalog import is_gated, slug_of
from tools.connector_access.gate import allowed
from tools.connector_access.record import AccessUnreadable

logger = logging.getLogger(__name__)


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
    blocked = [name for name in servers if _blocked(name)] if isinstance(servers, dict) else []
    if not blocked:
        return []
    off = ", ".join(f"{_escape_toml_string(name)} = {{enabled = false}}" for name in blocked)
    return ["-c", f"mcp_servers={{{off}}}"]
