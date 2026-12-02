"""The owner-level Codemode switch: one ``codemode.enabled`` in the owner profile's config.yaml.

Codemode (the third-party ``codemode`` plugin) lets the model run one script that calls many connector
tools. It is off until the owner turns it on, for every bot and connector at once, so the switch lives
in the default profile's config.yaml, never in the config of the profile a turn happens to run in.
Every read here derives that file from an explicit home (never ``os.environ``) and fails closed: an
unreadable config, a non-boolean value or a managed overlay that pins it off all mean "off".
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Callable

from tools.mcp_tool_schema import MCP_TOOL_NAME_PREFIX

logger = logging.getLogger(__name__)

CODEMODE_TOOL = "codemode"
CODEMODE_PLUGIN = "codemode"
CODEMODE_CONFIG_KEY = "codemode.enabled"
DISABLED_MESSAGE = "Codemode is off. Turn it on in Settings."
NO_TURN_MESSAGE = "Connector actions can only run from an active chat turn."


def owner_home(home: str | Path) -> Path:
    """The owner (default) profile's home for any profile's *home*."""
    from hermes_constants import get_default_hermes_root

    return get_default_hermes_root(home=home)


def codemode_enabled(home: str | Path) -> bool:
    """The owner's switch, as seen from a turn running under *home*."""
    from hermes_cli import managed_scope
    from hermes_cli.config_backend import read_config_doc

    try:
        doc = read_config_doc(owner_home(home) / "config.yaml")
        merged = managed_scope.apply_managed_overlay(doc if isinstance(doc, dict) else {})
        section = merged.get("codemode") if isinstance(merged, dict) else None
        return isinstance(section, dict) and section.get("enabled") is True
    except Exception:
        logger.warning("Codemode switch unreadable; treating it as off", exc_info=True)
        return False


def codemode_available(home: str | Path) -> bool:
    """True when the owner has at least one connected MCP connector tool Codemode could call."""
    from tools.registry import registry

    return bool(registry.exposable_names_for_scope(str(owner_home(home)), prefix=MCP_TOOL_NAME_PREFIX))


def codemode_refusal(tool_name: str, home: str | Path) -> str | None:
    """The refusal for a direct call of the ``codemode`` tool while the owner has it off."""
    if tool_name != CODEMODE_TOOL or codemode_enabled(home):
        return None
    return DISABLED_MESSAGE


def gated_check_fn(tool_name: str, check_fn: Callable | None, *, plugin_owned: bool) -> Callable | None:
    """*check_fn* for a plugin's ``codemode`` tool, hidden from ``tools[]`` while the owner has it off.

    Evaluated when a session builds its tool list, so a flip reaches new sessions only; running ones
    keep their list (prompt cache) and are refused at call time instead."""
    if tool_name != CODEMODE_TOOL or not plugin_owned:
        return check_fn
    from hermes_constants import get_hermes_home
    from tools.registry import no_cache_check_fn

    def check() -> bool:
        return codemode_enabled(get_hermes_home()) and (check_fn is None or bool(check_fn()))

    return no_cache_check_fn(check)
