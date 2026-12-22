from agent.interim_delivery import InterimPolicy
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from gateway.audience.model import Audience
from gateway.config import GatewayConfig, Platform, PlatformConfig
from gateway.pairing import PairingStore
from gateway.run import GatewayRunner
from gateway.run_turn_runner import TurnRunner
from gateway.session import SessionSource
from gateway.session_policy import _resolve_toolsets
from hermes_cli.tools_config import _get_platform_tools
from tools.message_agent_tool import ensure_message_agent_tool, message_agent_authorized
from bots.dm_coordination import approved_chat
from tools.core_tool_guarantee import ensure_core_tools, stage_core_tools
from tools.toolsets import resolve_toolset

OWNER, STRANGER = "U_OWNER", "U_STRANGER"
PIN = ["terminal", "file", "code_execution", "skills"]
CONFIG = {"platform_toolsets": {"slack": PIN, "discord": PIN, "telegram": PIN, "webhook": ["web"]}}
SURFACES = [Platform.SLACK, Platform.DISCORD, Platform.TELEGRAM]


@pytest.fixture(autouse=True)
def isolated_gates(monkeypatch):
    for name in ("SLACK", "DISCORD", "TELEGRAM"):
        for suffix in ("ALLOWED_USERS", "ALLOW_ALL_USERS", "ALLOW_BOTS", "GROUP_ALLOWED_CHATS",
                       "GROUP_ALLOWED_USERS"):
            monkeypatch.delenv(f"{name}_{suffix}", raising=False)
    monkeypatch.delenv("GATEWAY_ALLOWED_USERS", raising=False)
    monkeypatch.delenv("GATEWAY_ALLOW_ALL_USERS", raising=False)


@pytest.fixture
def bot_home():
    home = Path(os.environ["HERMES_HOME"])
    (home / "profile.yaml").write_text("ui_meta:\n  hermes-bots:\n    shape: cloud\n", encoding="utf-8")
    return home


def _runner(platform=Platform.SLACK) -> GatewayRunner:
    runner = object.__new__(GatewayRunner)
    runner.config = GatewayConfig(platforms={platform: PlatformConfig(enabled=True, token="t")})
    runner.adapters = {}
    runner._profile_adapters = {}
    runner._primary_profile_name = "default"
    runner.pairing_store = PairingStore(profile="default")
    runner.pairing_stores = {"default": runner.pairing_store}
    return runner


def _source(platform=Platform.SLACK, user=OWNER, chat_type="dm", **kw) -> SessionSource:
    chat = "D1" if chat_type == "dm" else "C1"
    return SessionSource(platform=platform, chat_id=chat, chat_type=chat_type, user_id=user, **kw)


def _tools(toolset_names) -> set[str]:
    return {tool for name in toolset_names for tool in resolve_toolset(name)}


def _chat_tools(runner, source, config=CONFIG) -> set[str]:
    return _tools(runner._resolve_turn_toolsets(config, source, source.platform.value)[0])


def _bot_chat_tools(config=CONFIG) -> set[str]:
    return _tools(_resolve_toolsets({}, dict(config), "ios", False, bot=True)) - _tools(["iphone", "secure_form"])


def _platform_selection(platform=Platform.SLACK) -> set[str]:
    return _tools(_get_platform_tools(CONFIG, platform.value))


def _turn_agent(runner, source, *, session_key="k", posture=None):
    turn = TurnRunner.__new__(TurnRunner)
    turn._runner = runner
    turn._ctx = SimpleNamespace(
        posture=posture, source=source, session_key=session_key, session_id=session_key, user_config={},
        enabled_toolsets=["terminal"], disabled_toolsets=None, interim_policy=InterimPolicy.NONE,
        _interrupt_depth=0, AIAgent=None)
    turn._skip_context_files = lambda platform_key: False
    turn._cached_sid_is_dead = lambda lock, cache: (None, False)
    turn._current_message_count = lambda: 0
    turn._build_fresh_agent = lambda *a, **k: SimpleNamespace(
        tools=[], valid_tool_names=set(), persistence=None, session_id=None, _session_db=None)
    route = {"model": "m", "runtime": {"provider": "custom"}}
    agent, reused = turn._resolve_turn_agent(route, source.platform.value, "", 5, None, {})
    return agent, reused


def _cached(runner):
    import threading
    from collections import OrderedDict

    runner._agent_cache, runner._agent_cache_lock = OrderedDict(), threading.Lock()
    runner._enforce_agent_cache_cap = lambda: None
    runner._apply_fallback_chain_to_agent = lambda agent, chain: None
    runner._refresh_fallback_model = lambda: None
    runner._extract_cache_busting_config = lambda config: {}
    runner._init_cached_agent_for_turn = lambda agent, depth: None
    return runner


def _can_message_bots(runner, source, **kw) -> bool:
    agent, _ = _turn_agent(_cached(runner), source, **kw)
    ensure_message_agent_tool(agent)
    return "message_agent" in agent.valid_tool_names


@pytest.mark.parametrize("platform", SURFACES)
@pytest.mark.parametrize("chat_type", ["dm", "group"])
def test_an_allowlisted_user_gets_every_bot_chat_tool_and_can_message_bots(
        bot_home, monkeypatch, platform, chat_type):
    monkeypatch.setenv(f"{platform.value.upper()}_ALLOWED_USERS", OWNER)
    runner, source = _runner(platform=platform), _source(platform, chat_type=chat_type)
    assert _bot_chat_tools() - _chat_tools(runner, source) == set()
    assert not _chat_tools(runner, source) & _tools(["iphone", "secure_form"])
    assert {"terminal", "read_file", "execute_code", "clarify", "commitment", "cronjob_manage"} <= _chat_tools(
        runner, source)
    assert _can_message_bots(runner, source)


def test_a_paired_user_is_approved(bot_home):
    runner = _runner()
    code = runner.pairing_store.generate_code("slack", OWNER)
    assert runner.pairing_store.approve_code("slack", code)
    assert _bot_chat_tools() - _chat_tools(runner, _source()) == set()
    assert _can_message_bots(runner, _source())


def test_a_discord_role_holder_is_approved(bot_home, monkeypatch):
    monkeypatch.setenv("DISCORD_ALLOWED_USERS", "someone-else")
    runner = _runner(platform=Platform.DISCORD)
    assert _can_message_bots(runner, _source(Platform.DISCORD, chat_type="group", role_authorized=True))


STRANGERS = {
    "unlisted": ({"SLACK_ALLOWED_USERS": OWNER}, {}),
    "platform-allow-all": ({"SLACK_ALLOW_ALL_USERS": "true"}, {}),
    "gateway-allow-all": ({"GATEWAY_ALLOW_ALL_USERS": "true"}, {}),
    "wildcard": ({"SLACK_ALLOWED_USERS": "*"}, {}),
    "bot-sender": ({"SLACK_ALLOWED_USERS": STRANGER, "SLACK_ALLOW_BOTS": "all"}, {"is_bot": True}),
    "no-user-id": ({"SLACK_ALLOW_ALL_USERS": "true"}, {"user": None}),
}


@pytest.mark.parametrize("case", STRANGERS)
def test_a_sender_nobody_approved_by_name_keeps_the_restricted_set(bot_home, monkeypatch, case):
    env, source_kw = STRANGERS[case]
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    runner = _runner()
    source = _source(**{"user": STRANGER, "chat_type": "group", **source_kw})
    assert _chat_tools(runner, source) == _platform_selection()
    assert not _can_message_bots(runner, source)


def test_a_chat_wide_grant_does_not_approve_its_members(bot_home, monkeypatch):
    monkeypatch.setenv("TELEGRAM_GROUP_ALLOWED_CHATS", "C1")
    runner = _runner(platform=Platform.TELEGRAM)
    source = _source(Platform.TELEGRAM, user=STRANGER, chat_type="group")
    assert runner._is_user_authorized(source)
    assert _chat_tools(runner, source) == _platform_selection(Platform.TELEGRAM)
    assert not _can_message_bots(runner, source)


def test_webhook_turns_keep_their_own_tools_and_a_bot_can_message_teammates(bot_home):
    runner = _runner(platform=Platform.WEBHOOK)
    source = _source(Platform.WEBHOOK, user="webhook:route")
    assert _chat_tools(runner, source) == _platform_selection(Platform.WEBHOOK)
    assert _can_message_bots(runner, source)


def test_a_member_session_never_gets_bot_messaging(bot_home, monkeypatch):
    from gateway.audience.posture import posture_for_key

    monkeypatch.setenv("SLACK_ALLOWED_USERS", OWNER)
    source = _source(chat_type="group", audience=Audience.MEMBER)
    posture = posture_for_key("agent:main:slack:group:C1:~member")
    assert not _can_message_bots(_runner(), source, posture=posture)
    assert not _can_message_bots(_runner(), _source(chat_type="group"), posture=posture)


def test_an_install_without_bots_keeps_the_platform_selection(monkeypatch):
    monkeypatch.setenv("SLACK_ALLOWED_USERS", OWNER)
    runner = _runner()
    assert _chat_tools(runner, _source()) == _platform_selection()
    assert not _can_message_bots(runner, _source())


def test_globally_disabled_toolsets_stay_off_for_approved_users(bot_home, monkeypatch):
    monkeypatch.setenv("SLACK_ALLOWED_USERS", OWNER)
    config = {**CONFIG, "agent": {"disabled_toolsets": ["terminal"]}}
    enabled, disabled = _runner()._resolve_turn_toolsets(config, _source(), "slack")
    assert "terminal" not in enabled and disabled == ["terminal"]


def test_revoking_approval_does_not_reuse_the_approved_agent(bot_home, monkeypatch):
    monkeypatch.setenv("SLACK_ALLOWED_USERS", OWNER)
    runner = _cached(_runner())
    approved, _ = _turn_agent(runner, _source())
    again, reused = _turn_agent(runner, _source())
    assert reused and again is approved
    monkeypatch.setenv("SLACK_ALLOWED_USERS", "someone-else")
    monkeypatch.setenv("SLACK_ALLOW_ALL_USERS", "true")
    revoked, reused = _turn_agent(runner, _source())
    assert not reused
    ensure_message_agent_tool(revoked)
    assert "message_agent" not in revoked.valid_tool_names


def test_webhook_session_of_a_bot_gets_message_agent(bot_home):
    runner = _cached(_runner(platform=Platform.WEBHOOK))
    agent, _ = _turn_agent(runner, _source(Platform.WEBHOOK, user="hook"))
    assert message_agent_authorized(agent)
    assert ensure_core_tools(agent) == []
    assert {t['function']['name'] for t in agent.tools} >= {'message_agent'} and 'message_agent' in agent.valid_tool_names


def test_webhook_session_for_a_member_audience_stays_without_it(bot_home):
    runner = _cached(_runner(platform=Platform.WEBHOOK))
    agent, _ = _turn_agent(runner, _source(Platform.WEBHOOK, user="hook", audience=Audience.MEMBER))
    assert not message_agent_authorized(agent)


@pytest.mark.parametrize("label, audience, allowed", [
    ("gui", Audience.OWNER, True), ("ios", Audience.OWNER, True), ("bot_room", Audience.OWNER, False),
    ("kanban", Audience.OWNER, False), ("a2a", Audience.OWNER, False), ("gui", Audience.MEMBER, False)])
def test_a_chat_in_the_owners_own_app_can_message_bots_whatever_its_title(bot_home, label, audience, allowed):
    from gateway.session_policy import _ACTIVE_POLICY

    token = _ACTIVE_POLICY.set(SimpleNamespace(source=label))
    try:
        agent, _ = _turn_agent(_cached(_runner(platform=Platform.LOCAL)), _source(Platform.LOCAL, user="owner", audience=audience))
    finally:
        _ACTIVE_POLICY.reset(token)
    assert message_agent_authorized(agent) is allowed


def test_slack_owner_chat_keeps_message_agent_through_a_rebuild(bot_home, monkeypatch):
    monkeypatch.setenv("SLACK_ALLOWED_USERS", "U_OWNER")
    agent, _ = _turn_agent(_cached(_runner()), _source())
    assert ensure_core_tools(agent) == []
    staged, names = [], set()
    stage_core_tools(agent, staged, names)
    assert names == {"message_agent", "skills_list", "skill_view", "read_file"}


@pytest.mark.asyncio
async def test_a_slack_background_task_of_an_approved_user_can_message_bots(bot_home, monkeypatch):
    from unittest.mock import AsyncMock, MagicMock, patch

    monkeypatch.setenv("SLACK_ALLOWED_USERS", OWNER)
    runner = _runner()
    runner.adapters[Platform.SLACK] = adapter = AsyncMock(spec=["send", "extract_media", "extract_images"])
    adapter.extract_media = lambda text: ([], text)
    adapter.extract_images = lambda text: ([], text)
    runner.session_store = MagicMock(get_model_override=MagicMock(return_value=None))
    runner._voice_mode, runner._session_db, runner._reasoning_config = {}, None, None
    runner._provider_routing, runner._fallback_model, runner._background_tasks = {}, None, set()
    agent = MagicMock(run_conversation=MagicMock(return_value={"final_response": "done", "messages": []}))
    with patch("gateway.run._resolve_runtime_agent_kwargs", return_value={"api_key": "k"}), \
         patch("gateway.run._load_gateway_config", return_value={}), \
         patch("run_agent.AIAgent", return_value=agent):
        await runner._run_background_task("hi", _source(), "bg_slack")
    assert agent._approved_bot_chat is True
