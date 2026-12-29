"""One bot has one browser: its subagents run side by side and take turns only from their first browser call on."""

from __future__ import annotations

import threading
from typing import Any

from agent.subagents.registry import ancestors

_POLL_SECONDS = 1.0
_DESKTOP_TOOLS = ("browser_", "computer_use")
_WRAPPERS = frozenset({"execute_code", "tool_call"})  # these reach the browser through their arguments

_turn = threading.Condition()
# profile -> subagents using its browser, the innermost last: one that joins its own subagent lends it the browser.
_holders: dict[str, list[Any]] = {}
_waiting: set[int] = set()


def _may_browse(call: Any) -> bool:
    name = call.function.name
    return name.startswith(_DESKTOP_TOOLS) or (
        name in _WRAPPERS and any(tool in str(call.function.arguments) for tool in _DESKTOP_TOOLS))


def _take(profile: str, agent: Any) -> bool:
    holders = _holders.setdefault(profile, [])
    if any(holder is agent for holder in holders):
        return True
    if holders and not any(holders[-1] is ancestor for ancestor in ancestors(agent)):
        return False
    holders.append(agent)
    return True


def wait_for_browser(agent: Any, tool_calls: list) -> None:
    """Before a round that may use the browser: hold *agent* until its bot's browser is free, then keep it until
    ``release_browser``. A stopped subagent gives up, and the executor then skips its calls.
    Each poll counts as activity: the wait is no stall, and the holder has its own stall clock."""
    profile = getattr(agent, "_delegate_browser", None)
    if not isinstance(profile, str) or not any(map(_may_browse, tool_calls)):
        return
    with _turn:
        try:
            while agent._delegate_browser and not agent._interrupt_requested and not _take(profile, agent):
                _waiting.add(id(agent))
                agent._touch_activity("waiting for the browser, another subagent uses it")
                _turn.wait(_POLL_SECONDS)
        finally:
            _waiting.discard(id(agent))


def release_browser(agent: Any) -> None:
    with _turn:
        agent._delegate_browser = None  # a worker abandoned by its job must not take the browser afterwards
        for holders in _holders.values():
            holders[:] = [holder for holder in holders if holder is not agent]
        _turn.notify_all()


def waits_for_browser(agent: Any) -> bool:
    return id(agent) in _waiting
