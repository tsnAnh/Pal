"""Agent-level ("inline") tool executors shared by the sequential and concurrent tool paths.

These tools need live ``AIAgent`` state (stores, callbacks, session DB) and therefore
bypass the tool registry. Each executor is ``fn(agent, args, ctx) -> result``; the
table replaces two hand-maintained if/elif chains (``invoke_tool`` and
``execute_tool_calls_sequential``) that had drifted apart. Tool modules are imported
lazily at call time so ``patch("tools.x.y")`` in tests keeps working.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from importlib import import_module
from typing import Any, Callable, Dict, Optional, Tuple

from agent.memory_context import fence_recalled_context
from agent.prompt_cache_scope import conversation_id
from tools.arg_coercion import coerce_tool_args
from tools.arg_validation import call_with_arg_checks
from tools.registry import registry

logger = logging.getLogger(__name__)


def tool_hook_ids(agent, effective_task_id: str, tool_call_id: Optional[str]) -> dict[str, str]:
    """Identity kwargs every tool hook/middleware call carries (all coerced to ``""``)."""
    return {
        "task_id": effective_task_id or "",
        "session_id": getattr(agent, "session_id", "") or "",
        "tool_call_id": tool_call_id or "",
        "turn_id": getattr(agent, "_current_turn_id", "") or "",
        "api_request_id": getattr(agent, "_current_api_request_id", "") or "",
        "conversation_id": conversation_id(agent),
    }


def emit_on_tool_start(
    agent,
    *,
    function_name: str,
    function_args: dict,
    effective_task_id: str,
    tool_call_id: Optional[str],
    middleware_trace: Optional[list] = None,
) -> None:
    """Emit the non-blocking ``on_tool_start`` observer hook after authorization (fail-open)."""
    try:
        from hermes_cli.lifecycle import has_hook, invoke_hook
        if not has_hook("on_tool_start"):
            return
        invoke_hook(
            "on_tool_start",
            tool_name=function_name,
            args=function_args if isinstance(function_args, dict) else {},
            **tool_hook_ids(agent, effective_task_id, tool_call_id),
            middleware_trace=list(middleware_trace or []),
        )
    except Exception as exc:  # health: allow BLE001 -- fail-open observer must never block tool execution
        logger.debug("on_tool_start hook error: %s", exc)


def emit_terminal_post_tool_call(
    agent,
    *,
    function_name: str,
    function_args: dict,
    result: Any,
    effective_task_id: str,
    tool_call_id: Optional[str],
    duration_ms: int = 0,
    status: Optional[str] = None,
    error_type: Optional[str] = None,
    error_message: Optional[str] = None,
    middleware_trace: Optional[list] = None,
    cancellation: Optional[dict] = None,
) -> None:
    """Emit the one terminal ``post_tool_call`` hook for a tool_call_id (best-effort)."""
    try:
        from tools.calls import _emit_post_tool_call_hook
        _emit_post_tool_call_hook(
            function_name=function_name,
            function_args=function_args,
            result=result,
            **tool_hook_ids(agent, effective_task_id, tool_call_id),
            duration_ms=duration_ms,
            status=status,
            error_type=error_type,
            error_message=error_message,
            middleware_trace=list(middleware_trace or []),
            cancellation=cancellation,
        )
    except Exception:
        pass


def block_tool_call(agent, message: str, error_type: str, *, details: Optional[dict] = None, **call: Any) -> str:
    """The result of a call refused before dispatch, reported to ``post_tool_call`` as blocked."""
    result = json.dumps({"error": message, **(details or {})}, ensure_ascii=False)
    emit_terminal_post_tool_call(
        agent, result=result, status="blocked", error_type=error_type, error_message=message, **call)
    return result


def apply_transform_tool_result(
    agent,
    *,
    function_name: str,
    function_args: dict,
    result: Any,
    effective_task_id: str,
    tool_call_id: Optional[str],
    duration_ms: int = 0,
) -> Any:
    """Apply ``transform_tool_result`` to an inline-dispatched tool's result.

    Registry tools get this inside ``handle_function_call``; inline executors never
    reach it, so the agent paths call the same helper (after the terminal
    ``post_tool_call``) to keep the hook's "every tool" contract. Fail-open."""
    try:
        from tools.calls import _apply_transform_tool_result_hook
        from tools.context import CallIds
        return _apply_transform_tool_result_hook(
            function_name, function_args, result, duration_ms,
            CallIds(**tool_hook_ids(agent, effective_task_id, tool_call_id)),
        )
    except Exception:
        return result


@dataclass
class InlineToolContext:
    """Per-call state an inline executor may need beyond its arguments."""

    effective_task_id: str
    tool_call_id: Optional[str] = None
    messages: Optional[list] = None


InlineToolExecutor = Callable[[Any, dict, InlineToolContext], Any]

# ``(kwarg, args_key)`` → ``args.get(key)``; ``(kwarg, args_key, default)`` → ``args.get(key, default)``.
_ArgSpec = tuple[Any, ...]


def _call_tool(module: str, func: str, args: dict, arg_specs: tuple[_ArgSpec, ...], **fixed: Any) -> Any:
    """Import ``module.func`` lazily and call it with args mapped per ``arg_specs`` plus ``fixed``."""
    fn = getattr(import_module(module), func)
    return fn(**{spec[0]: args.get(*spec[1:]) for spec in arg_specs}, **fixed)


def _tool(
    module: str, func: str, *arg_specs: _ArgSpec, **fixed: Callable[[Any, InlineToolContext], Any],
) -> InlineToolExecutor:
    """Executor calling ``module.func`` with mapped args plus ``fixed`` kwargs computed from ``(agent, ctx)``."""
    def _exec(agent, args: dict, ctx: InlineToolContext) -> Any:
        return _call_tool(module, func, args, arg_specs, **{k: f(agent, ctx) for k, f in fixed.items()})
    return _exec


def _session_search(agent, args: dict, ctx: InlineToolContext) -> Any:
    session_db = agent._get_session_db_for_recall()
    if not session_db:
        from storage_user_copy import format_session_db_unavailable

        return json.dumps({"success": False, "error": format_session_db_unavailable()})
    return _call_tool(
        "tools.session_search_tool", "session_search", args,
        (
            ("query", "query", ""), ("role_filter", "role_filter"), ("limit", "limit"),
            ("session_id", "session_id"), ("around_message_id", "around_message_id"),
            ("window", "window", 5), ("sort", "sort"), ("profile", "profile"),
            ("detail", "detail", "adaptive"), ("after", "after"), ("before", "before"),
            ("exclude_session_ids", "exclude_session_ids"),
        ),
        db=session_db, persistence=getattr(agent, "persistence", None), current_session_id=agent.session_id,
    )


def _memory(agent, args: dict, ctx: InlineToolContext) -> Any:
    from agent.system_prompt import _agent_home
    from tools.memory_tool_store import (
        consume_last_committed_scope_version,
        reset_last_committed_scope_version,
    )

    reset_last_committed_scope_version()
    result = _call_tool(
        "tools.memory_tool", "memory_tool", args,
        (
            ("action", "action"), ("target", "target"), ("content", "content"),
            ("old_text", "old_text"), ("new_text", "new_text"), ("operations", "operations"),
            ("heading", "heading"),
        ),
        store=agent._memory_store, home=_agent_home(agent),
    )
    captured_version = consume_last_committed_scope_version()
    # Mirror built-in memory writes to external providers; gating lives in
    # MemoryManager.notify_memory_tool_write.
    if agent._memory_manager:
        store = agent._memory_store
        scope_version = captured_version
        if scope_version is None:
            committed_version = getattr(store, "committed_version", None)
            if callable(committed_version):
                scope_version = committed_version(str(args.get("target") or "memory"))
        agent._memory_manager.notify_memory_tool_write(
            result,
            args,
            build_metadata=lambda: agent._build_memory_write_metadata(
                task_id=ctx.effective_task_id,
                tool_call_id=ctx.tool_call_id,
            ),
            scope_version=scope_version,
        )
    return result


def _browser_vault(agent, args: dict, ctx: InlineToolContext) -> Any:
    # The preview transport is the agent's GUI callback, which registry dispatch never forwards.
    import tools.browser_vault_tool  # registers the real handler
    from tools.calls import _approval_observability, dispatch_registry
    from tools.context import CallIds

    # A plugin may override browser_vault: give its handler (and the approval prompts it raises)
    # the same session/turn identity the registry path in tools.calls._execute_tool binds. No
    # turn_origin: a plugin fork never holds an inline tool (plugin_session_fork.fork_tool_allowlist).
    ids = CallIds(**tool_hook_ids(agent, ctx.effective_task_id, ctx.tool_call_id))
    with _approval_observability(ids, "browser_vault"):
        return dispatch_registry("browser_vault", args, ids, {
            "task_id": ctx.effective_task_id, "session_id": ids.session_id, "conversation_id": ids.conversation_id,
            "preview_callback": getattr(agent, "drive_preview_callback", None),
        })


def _manage_connections(agent, args: dict, ctx: InlineToolContext) -> Any:
    # The GUI callback lives on the agent; registry dispatch never forwards it.
    from tools.connectors import manage_connections
    from tools.connectors.gateway import config as gateway_config

    result = manage_connections(
        args, session_id=getattr(agent, "session_id", None), tool_call_id=ctx.tool_call_id,
        turn_id=getattr(agent, "_current_turn_id", None) or None,
        connection_callback=getattr(agent, "connection_callback", None),
        connectors_available=gateway_config.connectors_available,
        card_surface=getattr(agent, "platform", None) == "desktop",
    )
    _scope_in_connected_mcp_servers(agent, result)
    return result


def _scope_in_connected_mcp_servers(agent, result: Any) -> None:
    """Add the MCP servers this call connected to the agent's toolset selection.

    ``tool_describe``/``tool_call`` resolve names inside that selection, and it was fixed when the
    agent was built, so a server registered a moment ago is otherwise "not found" for the rest of
    the turn the result calls it available in. Only the selection changes; ``agent.tools`` does
    not, so the sent tool schema bytes stay the same."""
    enabled = getattr(agent, "enabled_toolsets", None)
    if enabled is None or "no_mcp" in enabled:  # None already means every toolset
        return
    try:
        targets = json.loads(result).get("targets") or []
    except (AttributeError, TypeError, ValueError):
        return
    connected = [
        str(t.get("name")) for t in targets
        if isinstance(t, dict) and t.get("kind") == "mcp" and t.get("state") == "connected"
        and (int(t.get("tool_count") or 0) > 0 or bool(t.get("tools")))
        and not t.get("disabled") and not t.get("removed")
    ]
    dropped = {
        str(t.get("name")) for t in targets
        if isinstance(t, dict) and t.get("kind") == "mcp" and t.get("state") == "connected"
        and (t.get("disabled") or t.get("removed"))
    }
    updated = [name for name in enabled if name not in dropped]
    added = [name for name in connected if name not in updated]
    if added or len(updated) != len(enabled):
        agent.enabled_toolsets = [*updated, *added]


def _text_beside_ask(agent, ctx: InlineToolContext) -> str:
    from agent.conversation_compression import _is_real_user_message
    messages = list(ctx.messages or ())
    since = max((i for i, message in enumerate(messages) if _is_real_user_message(message)), default=-1)
    turns = [message for message in messages[since + 1:] if message.get("role") == "assistant"]
    asking = next((i for i in range(len(turns) - 1, -1, -1)
                   if any(call.get("id") == ctx.tool_call_id for call in turns[i].get("tool_calls") or ())),
                  len(turns) - 1)
    for index in range(asking, -1, -1):
        turn = turns[index]
        if index < asking and any((call.get("function") or {}).get("name") == "clarify"
                                  for call in turn.get("tool_calls") or ()):
            return ""
        written = agent._last_dropped_text if turn is agent._last_dropped_row else turn.get("content")
        if text := fence_recalled_context(agent._strip_think_blocks(written).strip()):
            return text
    return ""


def _setup_mcp_shim(agent, args: dict, ctx: InlineToolContext) -> Any:
    # Replay shim for conversations whose cached prompt still names setup_mcp.
    # Not in _LEGACY_TOOL_ALIASES: inline tools bypass handle_function_call.
    return _manage_connections(agent, {
        "action": args.get("action", "enable"),
        "connectors": [{"name": args.get("server", ""), "mcp": True}],
    }, ctx)


def _secure_form(agent, args: dict, ctx: InlineToolContext) -> Any:
    from tools.secure_form_tool import secure_form_tool
    return secure_form_tool(args, callback=getattr(agent, "secure_form_callback", None))


def _serve_video_read(agent, args: dict, ctx: InlineToolContext) -> Any:
    """Serve only this agent's own client video_read route, resolving the id against this
    conversation's messages (a foreign or forged id is unknown)."""
    from agent.transports.codex import _is_openai_api_origin
    from agent.transports.video_read import model_reads_video, serve
    if not (getattr(agent, "api_mode", None) == "codex_responses"
            and _is_openai_api_origin(getattr(agent, "base_url", None))
            and model_reads_video(getattr(agent, "model", None))):
        return "Unknown video_id."
    # A turn rebuilt from the session DB holds its video as text; the request carried these parts instead.
    clips: dict = getattr(agent, "_clip_replay", None) or {}
    replayed = [{"role": "user", "content": parts} for parts in clips.get("parts", {}).values() if parts]
    return serve(args, [*(ctx.messages or ()), *replayed])


# Order is the historical if/elif order of ``execute_tool_calls_sequential``.
_RAW_INLINE_TOOL_EXECUTORS: dict[str, InlineToolExecutor] = {
    "todo_list": _tool(
        "tools.todo_tool", "todo_tool", ("todos", "todos"), ("merge", "merge", False),
        store=lambda agent, ctx: agent._todo_store,
    ),
    # Bot Mode teammate DM is injected, not registered: only a canonical Bot
    # Chat session carries the schema, and the tool re-gates on the title.
    "message_agent": _tool(
        "tools.message_agent_tool", "message_agent_tool", ("target", "target", ""), ("message", "message", ""),
        ("expects_reply", "expects_reply", True), ("cancel", "cancel", ""),
        ("constraints", "constraints", ""), ("expecting", "expecting", ""),
        task_id=lambda agent, ctx: ctx.effective_task_id, agent=lambda agent, ctx: agent,
    ),
    "session_search": _session_search,
    "memory": _memory,
    "clarify": _tool(
        "tools.clarify_tool", "clarify_tool", ("questions", "questions"),
        ("confirm_change", "confirm_change", False),
        callback=lambda agent, ctx: agent.clarify_callback, call_id=lambda agent, ctx: ctx.tool_call_id,
        queue=lambda agent, ctx: getattr(agent, "clarify_queue", None), details=_text_beside_ask,
    ),
    "secure_form": _secure_form,
    "browser_vault": _browser_vault,
    "manage_connections": _manage_connections,
    "setup_mcp": _setup_mcp_shim,
    "delegate_task": lambda agent, args, ctx: agent._dispatch_delegate_task(args, request_id=ctx.tool_call_id),
    # Reserved: only GPT-6.3 Astra's client video_read items produce this call (agent/transports/video_read.py).
    "video_read": _serve_video_read,
}


def _coerced(name: str, executor: InlineToolExecutor) -> InlineToolExecutor:
    def _exec(agent, args: dict, ctx: InlineToolContext) -> Any:
        from tools.context import hosted_tool_refusal
        if refusal := hosted_tool_refusal(name):  # the table is an execution primitive: same allowlist
            return json.dumps({"error": refusal}, ensure_ascii=False)
        return call_with_arg_checks(
            registry.get_entry(name), coerce_tool_args(name, args), lambda checked: executor(agent, checked, ctx))
    return _exec


INLINE_TOOL_EXECUTORS: dict[str, InlineToolExecutor] = {
    name: _coerced(name, executor) for name, executor in _RAW_INLINE_TOOL_EXECUTORS.items()
}

# ``invoke_tool`` (concurrent path) consults the memory manager right after these three
# names and before the remaining inline tools; ``message_agent`` falls through to the
# registry there (Bot Mode DM is only injected into the sequential path's schema).
INVOKE_TOOL_PRE_MEMORY_MANAGER_NAMES = frozenset({"todo_list", "session_search", "memory"})


def resolve_invoke_tool_executor(agent, function_name: str) -> Optional[InlineToolExecutor]:
    """Inline executor for ``invoke_tool`` (concurrent path), or None for registry dispatch.

    Precedence: todo_list/session_search/memory, then memory-manager tools, then the
    remaining inline tools (``message_agent`` excluded).
    """
    if function_name in INVOKE_TOOL_PRE_MEMORY_MANAGER_NAMES:
        return INLINE_TOOL_EXECUTORS[function_name]
    if is_memory_provider_tool(agent, function_name):
        return lambda agent, args, ctx: agent._memory_manager.handle_tool_call(
            function_name, args,
            caller_gsk=(getattr(agent, "_gateway_session_key", "") or ""),
        )
    if function_name == "message_agent":
        return None
    return INLINE_TOOL_EXECUTORS.get(function_name)


def is_memory_provider_tool(agent, function_name: str) -> bool:
    """``function_name`` is served by the agent's memory provider (both paths, before the registry)."""
    memory_manager = getattr(agent, "_memory_manager", None)
    if not memory_manager:
        return False
    claimed = getattr(agent, "_memory_provider_tool_names", None)
    if isinstance(claimed, (set, frozenset)):
        return function_name in claimed and memory_manager.has_tool(function_name)
    return memory_manager.has_tool(function_name)


def is_context_engine_tool(agent, function_name: str) -> bool:
    """``function_name`` is served by the agent's context engine (sequential path, before the registry)."""
    names = getattr(agent, "_context_engine_tool_names", None)
    return bool(names) and function_name in names


def pre_registry_route(function_name: str, agent: Any = None) -> Optional[str]:
    """Which seam dispatches ``function_name`` instead of its tool-registry handler on some path
    (``tools.calls.handle_function_call``, the sequential path, ``invoke_tool``), or None when every
    path reaches the registry handler: ``alias``, ``bridge``, ``inline``, ``connector``, and with
    ``agent`` also ``context_engine`` / ``memory_provider``. Each test is the one the dispatcher
    runs, so a registration under such a name never runs its own handler there."""
    from tools.calls import _AGENT_LOOP_TOOLS, _LEGACY_TOOL_ALIASES
    from tools.connectors import is_connector_name
    from tools.deferral import is_bridge_tool

    if function_name in _LEGACY_TOOL_ALIASES:
        return "alias"
    if is_bridge_tool(function_name):
        return "bridge"
    if function_name in INLINE_TOOL_EXECUTORS or function_name in _AGENT_LOOP_TOOLS:
        return "inline"
    if is_connector_name(function_name):
        return "connector"
    if agent is not None and is_context_engine_tool(agent, function_name):
        return "context_engine"
    if agent is not None and is_memory_provider_tool(agent, function_name):
        return "memory_provider"
    return None
