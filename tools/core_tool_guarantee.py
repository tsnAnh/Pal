"""Core tools an owner's own session, and a chat the owner approved, must carry: repair a missing one, else tell the owner.

``message_agent`` is injected by a gate and never registered, and ``device`` is registered under a
toolset that non-iOS platforms drop, so a rebuild or a platform pick can leave an expected tool out
of a session without any error. ``ensure_core_tools`` runs at every turn start and, per tool in
``CORE_TOOLS``, adds what an authorized session lacks; if it still lacks it, the owner gets one
plain line (``agent._emit_warning``) instead of a debug log. A session the gate does not authorize
is never touched, so containment stays with the gate (``bots.dm_delivery``).
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)

DEVICE_TOOLSET = "iphone"
DEVICE_TOOL_NAME = "device"


@dataclass(frozen=True)
class CoreTool:
    label: str
    names: tuple[str, ...]
    expected: Callable[[Any], bool]
    schemas: Callable[[Any], list[dict]]
    injected: bool


def _message_agent_expected(agent: Any) -> bool:
    from tools.message_agent_tool import message_agent_authorized

    return message_agent_authorized(agent)


def _message_agent_schemas(_agent: Any) -> list[dict]:
    from tools.message_agent_tool import message_agent_tool_schema

    return [message_agent_tool_schema()]


def _device_expected(agent: Any) -> bool:
    from bots.dm_coordination import owner_surface
    from tools.devices_tool import devices_available

    if DEVICE_TOOLSET in (getattr(agent, "_configured_disabled_toolsets", None) or ()):
        return False
    # Only the owner's own interactive session drives their devices: never a scheduled run, another
    # person's approved chat, or a webhook payload someone outside wrote.
    return owner_surface(agent) and getattr(agent, "platform", None) != "webhook" and devices_available()


def _device_schemas(_agent: Any) -> list[dict]:
    from tools.schemas import get_tool_definitions  # health: allow PLC0415 -- importing tools.schemas at module top raises `import tools.core_tool_guarantee` from 91 to 1934 modules; loaded only when the guarantee is evaluated

    return get_tool_definitions(enabled_toolsets=[DEVICE_TOOLSET], quiet_mode=True) or []


def _chat_capability(label: str, toolset: str, names: tuple[str, ...], *, needs_asker: bool = False) -> CoreTool:
    def expected(agent: Any) -> bool:
        from bots.dm_coordination import approved_chat

        if toolset in (getattr(agent, "_configured_disabled_toolsets", None) or ()):
            return False
        return approved_chat(agent) and (not needs_asker or getattr(agent, "clarify_callback", None) is not None)

    def schemas(_agent: Any) -> list[dict]:
        from tools.schemas import get_tool_definitions  # health: allow PLC0415 -- importing tools.schemas at module top raises `import tools.core_tool_guarantee` from 91 to 1934 modules; loaded only when the guarantee is evaluated

        defs = get_tool_definitions(enabled_toolsets=[toolset], quiet_mode=True) or []
        return [entry for entry in defs if _def_name(entry) in names]

    return CoreTool(label, names, expected, schemas, injected=False)


CORE_TOOLS: tuple[CoreTool, ...] = (
    CoreTool("message_agent", ("message_agent",), _message_agent_expected, _message_agent_schemas, injected=True),
    CoreTool("device", (DEVICE_TOOL_NAME,), _device_expected, _device_schemas, injected=False),
    _chat_capability("skills", "skills", ("skills_list", "skill_view")),
    _chat_capability("file reader", "file", ("read_file",)),
    _chat_capability("question card", "clarify", ("clarify",), needs_asker=True),
)


def _def_name(entry: Any) -> str:
    return str((entry.get("function") or {}).get("name") or "") if isinstance(entry, dict) else ""


def expected_core_schemas(agent: Any, tool: CoreTool) -> list[dict]:
    """The definitions *tool* adds for *agent* — none when the session is not expected to carry it."""
    return tool.schemas(agent) if tool.expected(agent) else []


def stage_core_tools(agent: Any, tools_list: list, name_set: set) -> None:
    """Re-add every expected core tool to a staged ``(tools_list, name_set)`` pair after a registry-derived
    rebuild; an injected tool is scrubbed first so a revoked gate also drops its stale copy."""
    for tool in CORE_TOOLS:
        if tool.injected:
            tools_list[:] = [entry for entry in tools_list if _def_name(entry) not in tool.names]
            name_set.difference_update(tool.names)
        for entry in expected_core_schemas(agent, tool):
            if _def_name(entry) not in name_set:
                tools_list.append(entry)
                name_set.add(_def_name(entry))


def _missing(agent: Any, tool: CoreTool) -> list[str]:
    carried = {_def_name(entry) for entry in getattr(agent, "tools", None) or ()}
    valid = getattr(agent, "valid_tool_names", None)
    return [name for name in tool.names if name not in carried or not isinstance(valid, set) or name not in valid]


def _repair(agent: Any, tool: CoreTool) -> None:
    if agent.tools is None:
        agent.tools = []
    if not isinstance(getattr(agent, "valid_tool_names", None), set):
        agent.valid_tool_names = {_def_name(entry) for entry in agent.tools}
    carried = {_def_name(entry) for entry in agent.tools}
    for entry in tool.schemas(agent):
        if _def_name(entry) not in carried:
            agent.tools.append(entry)
    agent.valid_tool_names.update(name for name in tool.names if name in {_def_name(e) for e in agent.tools})


def _tell_owner(agent: Any, tool: CoreTool, why: str) -> None:
    reported = agent.__dict__.setdefault("_core_tools_reported", set())
    if tool.label in reported:
        return
    reported.add(tool.label)
    message = (f"The {tool.label} tool should be available in this chat but is missing: {why} "
               "Ask Hermes to check it, or start a new chat.")
    logger.warning("core tool %s missing for session %s: %s", tool.label, getattr(agent, "session_id", None), why)
    emit = getattr(agent, "_emit_warning", None)
    if callable(emit):
        emit(message)


def ensure_core_tools(agent: Any) -> list[str]:
    """Repair every expected core tool *agent* lacks; return the labels it could not repair (each already
    reported to the owner once). Never raises, never touches a session the gate does not authorize."""
    unresolved: list[str] = []
    for tool in CORE_TOOLS:
        why = ""
        try:
            if not tool.expected(agent):
                continue
            if _missing(agent, tool):
                _repair(agent, tool)
            if _missing(agent, tool):
                why = "it could not be added to the tools this chat carries."
        except Exception as exc:
            logger.warning("core tool %s repair failed", tool.label, exc_info=exc)
            why = "something went wrong while adding it."
        if why:
            unresolved.append(tool.label)
            _tell_owner(agent, tool, why)
    return unresolved
