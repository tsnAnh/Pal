"""The system-prompt rules that have a bot answer quick work itself and hand longer work to a background job."""

from __future__ import annotations

from typing import Any, Optional

from agent.oneshot_footprint import agent_is_oneshot, agent_is_wake

DELEGATION_GUIDANCE = (
    "# Stay reachable\n"
    "The person must be able to reach you, so keep your turn short. Before your first tool call, decide: quick or "
    "job.\n"
    "- Quick: you can answer now, or one or two short lookups or edits finish it. Do it yourself.\n"
    "- Job: anything longer, such as research, browsing, a code change with tests, going through many files or "
    "messages, or planning. Call delegate_task first, without exploring (the job does that), then end the turn "
    "with one short line in the person's language saying what you started: no plan, no step-by-step text. If the "
    "results come back inside the call, answer from them.\n"
    "- One request is one job. Split it only when its parts are independent and each is long.\n"
    "- A follow-up goes to the job that has the work: action='steer' while it runs or waits, action='continue' "
    "once its result has arrived. Spawn only for new work.\n"
    "- Give a job the request in the person's own words, the decisions already made, the answer language and the "
    "limits.\n"
    "- A job cannot ask anyone. When it ends with a question, ask the person, then resume that same job with "
    "action='continue'.\n"
    "- Asked what is running, call action='list' and answer from it.\n"
    "- A job's report is a claim: check it yourself before saying something outside was changed.\n"
    "- If a job did not start, say so and claim nothing is running."
)


def delegation_guidance(agent: Any) -> Optional[str]:
    """``DELEGATION_GUIDANCE`` for sessions whose background results can come back after the turn ends."""
    if "delegate_task" not in agent.valid_tool_names or getattr(agent, "_delegate_depth", 0):
        return None
    from tools.delegate_task_tool import session_joins_delegation  # health: allow PLC0415 -- it imports the spawn path, which builds agents
    if agent_is_wake(agent) or agent_is_oneshot(agent) or session_joins_delegation(agent):
        return None
    return DELEGATION_GUIDANCE
