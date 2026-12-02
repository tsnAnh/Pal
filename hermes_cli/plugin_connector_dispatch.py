"""``ctx.dispatch_tool`` for a connector (``mcp__*``) tool: the call a plugin makes on the model's behalf.

A plugin that fans one tool call out into connector calls (Codemode) must not get a side door: each inner
call runs on the parent turn through the same request and execution middleware, plugin pre-hooks,
guardrails and owner approval as if the model had called it directly (``agent.managed_connector_call``).
It is refused, never run unmanaged, when no turn is running or the connector is not in this chat. The
Codemode plugin's calls are additionally admitted only while the owner's switch is on, re-checked before
and after the hooks so flipping it off stops a script already in flight.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from tools.codemode_gate import CODEMODE_PLUGIN, DISABLED_MESSAGE, NO_TURN_MESSAGE, codemode_enabled
from tools.registry import registry, tool_error


def dispatch_connector_tool(manager, plugin_name: str, tool_name: str, args: dict, kwargs: dict) -> Any:
    from agent.managed_connector_call import call_managed_connector_child
    from agent.running_tool_turn import running_tool_turn

    turn = running_tool_turn()
    if turn is None:
        return tool_error(NO_TURN_MESSAGE)
    home = Path(manager.home_path)
    if plugin_name == CODEMODE_PLUGIN:
        if not codemode_enabled(home):
            return tool_error(DISABLED_MESSAGE)
        still_admitted = lambda: codemode_enabled(home)
    else:
        still_admitted = lambda: True
    entry = registry.get_entry(tool_name)
    if entry is None:
        return tool_error(f"Unknown tool: {tool_name}")
    outcome = call_managed_connector_child(
        turn.agent, entry=entry, arguments=args if isinstance(args, dict) else {},
        task_id=str(kwargs.get("task_id") or turn.task_id), still_admitted=still_admitted,
    )
    return outcome.result
