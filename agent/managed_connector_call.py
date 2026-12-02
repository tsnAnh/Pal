"""Managed execution of one concrete connector child without a provider transcript row."""

from dataclasses import dataclass
from time import monotonic
from typing import Any, Callable
from uuid import uuid4

from agent.display import _detect_tool_failure
from agent.running_tool_turn import bound_call_admission
from agent.tool_executor import (
    _ToolCallRef,
    _dispatch_managed_registry_tool,
    _emit_tool_complete_and_risk,
    _run_agent_tool_execution_middleware,
    _tool_search_scoped_names,
)
from tools.connectors.data_use import record_data_use
from tools.interrupt import is_interrupted
from tools.mcp_tool_schema import MCP_TOOL_NAME_PREFIX
from tools.registry import ToolEntry, registry
from tools.tainted_turn_gate import bound_call_grant


@dataclass(frozen=True)
class ConnectorChildResult:
    call_id: str
    result: Any
    blocked: bool


def call_managed_connector_child(
    agent,
    *,
    entry: ToolEntry,
    arguments: dict,
    task_id: str,
    still_admitted: Callable[[], bool],
) -> ConnectorChildResult:
    """Execute on the parent worker. The caller owns the run lease and supplies live admission."""
    ref = _ToolCallRef(entry.name, arguments, task_id, f"child_{uuid4().hex}", [])

    def check_admission() -> str | None:
        if agent._interrupt_requested or is_interrupted() or not still_admitted():
            return "This connector action is no longer authorized for this run."
        if (not entry.name.startswith(MCP_TOOL_NAME_PREFIX)
                or registry.get_entry(entry.name) is not entry
                or (entry.name not in agent.valid_tool_names and entry.name not in _tool_search_scoped_names(agent))):
            return "This connector action is not available in this chat."
        return None

    parent_tool = agent._current_tool
    started = monotonic()
    try:
        with bound_call_grant(None):
            managed = _run_agent_tool_execution_middleware(
                agent, **ref.middleware_kwargs(), admission_check=check_admission,
                execute=lambda final_args: _dispatch_admitted(agent, ref, final_args, check_admission),
            )
        record_data_use(managed.data_use)
        ref.args, ref.trace = managed.args, managed.middleware_trace
        result = managed.result
        if not managed.blocked:
            ref.emit_post(agent, result, duration_ms=int((monotonic() - started) * 1000))
        if managed.dispatched and not managed.blocked:
            failed, _ = _detect_tool_failure(ref.name, result)
            result = agent._append_guardrail_observation(
                ref.name, ref.args, result, failed=failed, tool_call_id=ref.call_id, transcript_row=False,
            )
            _emit_tool_complete_and_risk(agent, ref, result, None, False)
        return ConnectorChildResult(ref.call_id, result, managed.blocked or not managed.dispatched)
    finally:
        agent._current_tool = parent_tool


def _dispatch_admitted(agent, ref, final_args: dict, check_admission: Callable[[], str | None]):
    with bound_call_admission(check_admission):
        return _dispatch_managed_registry_tool(agent, ref, final_args)
