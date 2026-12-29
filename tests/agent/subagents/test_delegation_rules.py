"""Every bot is told to stay reachable, a job never questions the person itself, and its question resumes it."""

import json
from unittest.mock import patch

import pytest

from agent.subagents import background
from agent.subagents.spawn import delegate_task
from agent.completion_notices.rendering import _format_async_delegation
from gateway.session_context import clear_session_vars, set_session_vars
from terminal_backends.process_registry import process_registry
from tests.agent.test_owner_proactive_guidance import _agent, _stable
from tests.tools.test_delegate_continue import _parent, _ScriptedModel
from tests.waiting import wait_until

HEADING = "# Stay reachable"
TOOLS = ["delegate_task", "terminal"]


@pytest.fixture(autouse=True)
def _clean():
    def drain():
        while not process_registry.completion_queue.empty():
            process_registry.completion_queue.get_nowait()
    background._reset_for_tests()
    drain()
    yield
    background._reset_for_tests()
    drain()


@pytest.mark.parametrize("platform", ["cli", "desktop", "tui", "telegram", "discord", "slack", "webhook", "api_server"])
def test_every_bot_surface_is_told_how_to_hand_off_work(platform):
    stable = _stable(_agent(platform=platform, valid_tool_names=TOOLS))
    assert stable.count(HEADING) == 1
    assert stable.count("delegate_task") >= 1
    for rule in ("action='steer'", "action='continue'", "action='list'", "one short line", "own words"):
        assert rule in stable, rule
    assert "split it into parallel subagents" not in stable


def _kanban_worker(monkeypatch):
    monkeypatch.setenv("HERMES_KANBAN_TASK", "made-up-card")
    return []


def _stateless_api_request(monkeypatch):
    return set_session_vars(platform="api_server", session_id="made-up-request", async_delivery=False)


@pytest.fixture
def bound_session(request, monkeypatch):
    tokens = request.param(monkeypatch) if request.param else []
    yield
    if tokens:
        clear_session_vars(tokens)


@pytest.mark.parametrize("overrides, bound_session", [
    (dict(platform="cli", valid_tool_names=["terminal"]), None),
    (dict(platform="cron"), None),
    (dict(platform="subagent", _delegate_depth=1), None),
    (dict(platform="cli", _oneshot_session=True), None),
    (dict(platform="telegram", tools=[{"type": "function", "function": {
        "name": "delegate_task", "description": "Parallel children are joined and their results return in this "
        "tool call.\n\n"}}]), None),
    (dict(platform="cli"), _kanban_worker),
    (dict(platform="api_server"), _stateless_api_request),
], ids=["no-delegation", "scheduled-run", "job", "one-shot", "joined-gateway", "kanban-worker", "stateless-api"],
    indirect=["bound_session"])
def test_sessions_that_cannot_get_a_result_later_are_not_told_to_hand_off(overrides, bound_session):
    assert HEADING not in _stable(_agent(**{"valid_tool_names": TOOLS, **overrides}))


@pytest.mark.parametrize("async_delivery, told", [(True, True), (False, False)], ids=["chat", "stateless"])
def test_a_rebuilt_prompt_keeps_the_rules_the_session_started_with(async_delivery, told):
    agent = _agent(platform="api_server", valid_tool_names=TOOLS)
    tokens = set_session_vars(platform="api_server", session_id="made-up-request", async_delivery=async_delivery)
    try:
        assert (HEADING in _stable(agent)) is told
    finally:
        clear_session_vars(tokens)
    tokens = set_session_vars(platform="api_server", session_id="made-up-request", async_delivery=not async_delivery)
    try:
        assert (HEADING in _stable(agent)) is told
    finally:
        clear_session_vars(tokens)


def test_the_tool_text_says_what_a_job_must_be_given():
    from tools.delegate_task_tool import _build_dynamic_schema_overrides

    schema = _build_dynamic_schema_overrides()
    context = schema["parameters"]["properties"]["tasks"]["items"]["properties"]["context"]["description"]
    assert "own words" in context
    assert "action='steer'" in schema["description"] and "action='continue'" in schema["description"]


def test_a_jobs_question_reaches_the_person_and_the_answer_resumes_the_same_job():
    model = _ScriptedModel()
    parent = _parent()
    with patch("run_agent.AIAgent", side_effect=model), \
            patch("gateway.clarify_queue.available", return_value=True):
        first = json.loads(delegate_task(tasks=[{"goal": "Book the made-up venue"}], background=True, parent_agent=parent))
        wait_until(lambda: not background.active_count(), what="the job to end")
        notice = _format_async_delegation(process_registry.completion_queue.get_nowait())
        sid = first["subagent_ids"][0]

        build = model.builds[0]
        assert "clarify" in build["disabled_toolsets"] and "clarify" not in build["enabled_toolsets"]
        assert "cannot ask" in build["ephemeral_system_prompt"]
        assert f"subagent_id={sid}" in notice

        answered = json.loads(delegate_task(action="continue", subagent_id=sid, message="Saturday, please",
                                            background=True, parent_agent=parent))
        assert answered["subagent_ids"] == [sid]
        wait_until(lambda: len(model.turns) == 2, what="the job to resume")
        wait_until(lambda: not background.active_count(), what="the job to end again")
    assert model.turns[1]["message"].endswith("Saturday, please")
    assert any("made-up venue" in str(row.get("content")) for row in model.turns[1]["history"])


@pytest.mark.parametrize("toolset", ["hermes-cli", "hermes-telegram", "hermes-discord", "hermes-api-server"])
def test_the_hand_off_tool_is_listed_in_full_not_hidden_behind_tool_search(toolset):
    from model_tools import get_tool_definitions

    definitions = get_tool_definitions(enabled_toolsets=[toolset], quiet_mode=True)
    listed = {t["function"]["name"]: t["function"] for t in definitions}
    assert "action='steer'" in listed["delegate_task"]["description"]
