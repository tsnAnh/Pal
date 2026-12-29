"""Core tools never vanish silently from the owner's sessions: ``message_agent`` and ``device``."""

import contextlib
import types
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from tools import core_tool_guarantee, devices_tool
from tools.message_agent_tool import message_agent_authorized, message_agent_tool
from tools.core_tool_guarantee import ensure_core_tools, stage_core_tools

DEVICE_DEFS = [{"type": "function", "function": {"name": name, "description": "", "parameters": {}}}
               for name in ("devices_list", "device")]


def _managed(tmp_path: Path) -> Path:
    home = tmp_path / ".hermes"
    profile = home / "profiles" / "chief"
    profile.mkdir(parents=True)
    (profile / "profile.yaml").write_text("ui_meta:\n  hermes-bots:\n    shape: cloud\n", encoding="utf-8")
    return home


def _desktop_agent(home: Path, title: str = "New chat"):
    """What ``tui_gateway._make_agent`` hands back for a Desktop chat, with the real marking path."""
    from tui_gateway.server import _make_agent

    built = types.SimpleNamespace(
        tools=[{"type": "function", "function": {"name": "read_file"}}], valid_tool_names={"read_file"},
        persistence=types.SimpleNamespace(
            scope=types.SimpleNamespace(profile_dir=home),
            sessions=types.SimpleNamespace(get_title=lambda _sid: title, get=lambda _sid: None)),
        session_id="s1", platform="tui", _session_title_hint=None, _bot_mode_protocol=True,
        _configured_disabled_toolsets=None, warnings=[])
    built._emit_warning = built.warnings.append
    runtime = {"provider": None, "base_url": None, "api_key": None, "api_mode": None, "command": None,
               "args": None, "credential_pool": None}
    with contextlib.ExitStack() as stack:
        for target, value in (("_load_cfg", {}), ("_get_db", MagicMock()), ("_load_tool_progress_mode", "compact"),
                              ("_load_reasoning_config", None), ("_load_service_tier", None),
                              ("_load_enabled_toolsets", None)):
            stack.enter_context(patch(f"tui_gateway.server.{target}", return_value=value))
        stack.enter_context(patch("tui_gateway.server._resolve_startup_runtime", return_value=("m", None)))
        stack.enter_context(patch("hermes_cli.runtime_provider.resolve_runtime_provider", return_value=runtime))
        stack.enter_context(patch("run_agent.AIAgent", return_value=built))
        return _make_agent("sid-1", "key-1")


def _names(agent) -> set[str]:
    return {tool["function"]["name"] for tool in agent.tools}


def _holds_message_agent(agent) -> bool:
    return "message_agent" in _names(agent) and "message_agent" in agent.valid_tool_names


def test_desktop_chat_not_titled_bot_chat_gets_message_agent(tmp_path):
    agent = _desktop_agent(_managed(tmp_path), title="New chat")
    assert message_agent_authorized(agent)
    assert ensure_core_tools(agent) == []
    assert _holds_message_agent(agent)


def test_desktop_message_agent_survives_a_tool_surface_rebuild(tmp_path):
    agent = _desktop_agent(_managed(tmp_path), title="New chat")
    ensure_core_tools(agent)
    staged, names = [{"type": "function", "function": {"name": "read_file"}}], {"read_file"}
    stage_core_tools(agent, staged, names)
    assert "message_agent" in names and "message_agent" in {t["function"]["name"] for t in staged}


def test_a_forged_call_from_an_unauthorized_session_still_gets_the_structured_error(tmp_path):
    agent = types.SimpleNamespace(
        persistence=types.SimpleNamespace(scope=types.SimpleNamespace(profile_dir=_managed(tmp_path)),
                                          sessions=types.SimpleNamespace(get_title=lambda _s: "Group: room-1", get=lambda _s: None,
                                                                         list_row=lambda _s: None),
                                          bindings=types.SimpleNamespace(conversation_ids=lambda sid: [sid])),
        session_id="s1", _session_title_hint=None, _bot_mode_protocol=True, tools=[], valid_tool_names=set())
    assert not message_agent_authorized(agent)
    assert ensure_core_tools(agent) == []
    assert agent.tools == []
    assert "only available" in message_agent_tool(target="researcher", message="hi", agent=agent)


def test_a_bot_that_switched_dms_off_stays_without_the_tool(tmp_path):
    agent = _desktop_agent(_managed(tmp_path))
    agent._bot_mode_protocol = False
    assert ensure_core_tools(agent) == []
    assert "message_agent" not in _names(agent)


def test_a_missing_message_agent_that_cannot_be_repaired_is_reported_once_in_plain_words(tmp_path, monkeypatch):
    agent = _desktop_agent(_managed(tmp_path))
    monkeypatch.setattr("tools.message_agent_tool.message_agent_tool_schema",
                        lambda: (_ for _ in ()).throw(RuntimeError("schema build exploded")))
    assert ensure_core_tools(agent) == ["message_agent"]
    assert ensure_core_tools(agent) == ["message_agent"]
    assert len(agent.warnings) == 1
    line = agent.warnings[0]
    assert "message_agent" in line and "missing" in line
    assert "RuntimeError" not in line and "Traceback" not in line


def test_desktop_chat_gets_the_device_tool_when_a_device_connector_is_on(tmp_path, monkeypatch):
    agent = _desktop_agent(_managed(tmp_path))
    monkeypatch.setattr(devices_tool, "devices_available", lambda: True)
    monkeypatch.setattr(core_tool_guarantee, "_device_schemas", lambda _agent: DEVICE_DEFS)
    monkeypatch.setattr("tools.schemas.get_tool_definitions", lambda **kw: DEVICE_DEFS)
    from tools.core_tool_guarantee import CORE_TOOLS

    assert "device" in _names_after(agent, CORE_TOOLS)
    assert "device" in agent.valid_tool_names
    staged, names = [], set()
    stage_core_tools(agent, staged, names)
    assert {"device", "devices_list"} <= names


def _names_after(agent, _tools) -> set[str]:
    assert ensure_core_tools(agent) == []
    return _names(agent)


def test_device_tool_missing_with_a_connector_on_is_reported(tmp_path, monkeypatch):
    agent = _desktop_agent(_managed(tmp_path))
    monkeypatch.setattr(devices_tool, "devices_available", lambda: True)
    monkeypatch.setattr("tools.schemas.get_tool_definitions", lambda **kw: [])
    assert ensure_core_tools(agent) == ["device"]
    assert len(agent.warnings) == 1 and "device" in agent.warnings[0]


@pytest.mark.parametrize("case", ["no connector", "toolset disabled by the owner", "webhook payload"])
def test_device_tool_is_never_added_where_it_is_not_expected(tmp_path, monkeypatch, case):
    agent = _desktop_agent(_managed(tmp_path))
    monkeypatch.setattr(devices_tool, "devices_available", lambda: case != "no connector")
    monkeypatch.setattr("tools.schemas.get_tool_definitions", lambda **kw: DEVICE_DEFS)
    if case == "toolset disabled by the owner":
        agent._configured_disabled_toolsets = ["iphone"]
    if case == "webhook payload":
        agent.platform = "webhook"
    ensure_core_tools(agent)
    assert not {"device", "devices_list"} & _names(agent)
    assert agent.warnings == []


def _surface_agent(home: Path, surface: str):
    from bots.dm_coordination import ScheduledRun, mark_approved_chat, mark_owner_surface

    agent = types.SimpleNamespace(
        persistence=types.SimpleNamespace(scope=types.SimpleNamespace(profile_dir=home),
                                          sessions=types.SimpleNamespace(get_title=lambda _s: "Untitled", get=lambda _s: None)),
        session_id="s1", platform=surface, _session_title_hint=None, _bot_mode_protocol=True,
        _configured_disabled_toolsets=None, tools=[{"type": "function", "function": {"name": "read_file"}}],
        valid_tool_names={"read_file"}, warnings=[])
    agent._emit_warning = agent.warnings.append
    if surface == "slack":
        mark_approved_chat(agent, True)
    elif surface == "webhook":
        mark_owner_surface(agent)
    elif surface == "cron":
        agent._scheduled_run = ScheduledRun("job-1", "Nightly report")
    return agent


@pytest.mark.parametrize("surface", ["slack", "webhook", "cron"])
def test_message_agent_is_present_and_survives_a_rebuild_on_every_gateway_surface(tmp_path, surface):
    agent = _surface_agent(_managed(tmp_path), surface)
    assert ensure_core_tools(agent) == []
    assert _holds_message_agent(agent)
    staged, names = [{"type": "function", "function": {"name": "read_file"}}], {"read_file"}
    stage_core_tools(agent, staged, names)
    assert "message_agent" in names and "message_agent" in {t["function"]["name"] for t in staged}
    assert agent.warnings == []


def _slack_chat_agent(home: Path, *, tools=(), approved=True, asks=True, disabled=None):
    agent = types.SimpleNamespace(
        tools=[{"type": "function", "function": {"name": name}} for name in tools], valid_tool_names=set(tools),
        persistence=types.SimpleNamespace(scope=types.SimpleNamespace(profile_dir=home)),
        session_id="slack-1", platform="slack", _session_title_hint=None, _bot_mode_protocol=True,
        _configured_disabled_toolsets=disabled, _approved_bot_chat=approved, warnings=[],
        clarify_callback=(lambda questions: {}) if asks else None)
    agent._emit_warning = agent.warnings.append
    return agent


SLACK_CAPABILITIES = {
    "skills": {"skills_list", "skill_view"},
    "file reader": {"read_file"},
    "question card": {"clarify"},
}


@pytest.mark.parametrize("capability", SLACK_CAPABILITIES)
def test_a_slack_chat_that_lost_a_capability_gets_it_back(tmp_path, capability):
    carried = set().union(*SLACK_CAPABILITIES.values()) - SLACK_CAPABILITIES[capability]
    agent = _slack_chat_agent(_managed(tmp_path), tools=carried | {"message_agent"})
    assert ensure_core_tools(agent) == []
    assert SLACK_CAPABILITIES[capability] <= _names(agent) and SLACK_CAPABILITIES[capability] <= agent.valid_tool_names
    assert agent.warnings == []


@pytest.mark.parametrize("capability", SLACK_CAPABILITIES)
def test_a_slack_capability_that_cannot_be_restored_is_named_once(tmp_path, monkeypatch, capability):
    monkeypatch.setattr("tools.schemas.get_tool_definitions", lambda **_: [])
    agent = _slack_chat_agent(_managed(tmp_path), tools={"message_agent"})
    assert capability in ensure_core_tools(agent)
    ensure_core_tools(agent)
    named = [line for line in agent.warnings if f"The {capability} tool" in line]
    assert len(named) == 1 and "missing" in named[0]


def test_capabilities_stay_off_where_the_chat_is_not_approved_or_the_owner_turned_them_off(tmp_path):
    home = _managed(tmp_path)
    stranger = _slack_chat_agent(home, approved=False)
    assert ensure_core_tools(stranger) == [] and not stranger.tools and not stranger.warnings
    quiet = _slack_chat_agent(home, asks=False, disabled=["skills"])
    ensure_core_tools(quiet)
    assert not _names(quiet) & {"skills_list", "skill_view", "clarify"} and "read_file" in _names(quiet)
