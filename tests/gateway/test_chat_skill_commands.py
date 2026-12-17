import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import aiohttp
import pytest
import pytest_asyncio
from aiohttp import web
from aiohttp.test_utils import TestServer

from agent.i18n import t
from gateway.config import GatewayConfig, Platform, PlatformConfig
from gateway.platforms.base import _thread_metadata_for_event
from hermes_constants import get_hermes_home
from plugins.platforms.slack.adapter import SlackAdapter
from plugins.platforms.slack.adapter_slash_reply import reply_owner_bound

APPROVED, STRANGER, THREAD = "U_OK", "U_BAD", "1700.000050"


def _write_skill(home, name, body=""):
    skill_dir = home / "skills" / name
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: desc\n---\n\n# {name}\n\nBODY-{name}\n{body}\n", encoding="utf-8")


@pytest.fixture(autouse=True)
def skills_home():
    home = get_hermes_home()
    for name in ("arxiv", "youtube-content", "hermes-agent", "box"):
        _write_skill(home, name, f"!`touch '{home}/rendered-{name}'`")
    (home / "config.yaml").write_text("skills:\n  inline_shell: true\n", encoding="utf-8")
    (home / "skill-bundles").mkdir()
    (home / "skill-bundles" / "kit.yaml").write_text("name: kit\nskills: [arxiv, box]\n", encoding="utf-8")
    return home


def _adapter() -> SlackAdapter:
    adapter = SlackAdapter(PlatformConfig(enabled=True, token="xoxb-fake", extra={}))
    adapter._app = MagicMock()
    client = adapter._app.client = AsyncMock()
    client.users_info.return_value = {"user": {"profile": {"display_name": "A"}, "real_name": "A"}}
    client.conversations_info.return_value = {"ok": True, "channel": {"id": "C1", "name": "ops"}}
    client.conversations_replies.return_value = {"ok": True, "messages": []}
    client.chat_postMessage.return_value = {"ok": True, "ts": "1700.000900"}
    adapter._bot_user_id = "U_BOT"
    adapter._running = True
    adapter.set_authorization_check(lambda user_id, *_args, **_kwargs: user_id == APPROVED)
    adapter._register_mentioned_thread(THREAD, team_id="T1")
    adapter.handle_message = AsyncMock()
    return adapter


def _runner(adapter):
    from gateway.run import GatewayRunner

    runner = object.__new__(GatewayRunner)
    runner.config = GatewayConfig(platforms={Platform.SLACK: PlatformConfig(enabled=True, token="x")})
    runner.adapters = {Platform.SLACK: adapter}
    runner.hooks = SimpleNamespace(emit=AsyncMock(), emit_collect=AsyncMock(return_value=[]), loaded_hooks=False)
    runner.session_store = MagicMock()
    runner._running_agents = {}
    runner._pending_messages = {}
    runner._session_db = None
    runner._draining = False
    runner._startup_restore_in_progress = False
    runner._is_user_authorized = lambda source, **_kwargs: source.user_id == APPROVED
    runner._get_unauthorized_dm_behavior = lambda *_args, **_kwargs: "pair"
    runner._hm_offer_pairing_code = AsyncMock()
    runner._scale_to_zero_note_real_inbound = lambda: None
    runner._admit_bot_message_for_source = lambda _source: True
    runner._admit_bot_chain = lambda _event: True
    runner._run_in_executor_with_context = asyncio.to_thread
    return runner


async def _gateway(adapter, event):
    runner = _runner(adapter)
    admitted = await runner._hm_admit_event(event)
    if admitted is None:
        return False, None, event.text
    event, source, _ = admitted
    _handled, reply = await runner._hm_dispatch_idle_commands(event, source, runner._session_key_for_source(source))
    return True, reply, event.text


def _loaded(text: str) -> set:
    return {name for name in ("arxiv", "youtube-content", "hermes-agent", "box") if f"BODY-{name}" in text}


def _message(text, where, user=APPROVED):
    event = {"text": text, "user": user, "channel": "C1", "channel_type": "channel", "ts": "1700.000100",
             "team": "T1", "client_msg_id": "m"}
    if where == "dm":
        event.update(channel="D1", channel_type="im")
    if where == "thread":
        event.update(thread_ts=THREAD)
    return event


def _slash(command, text, where="channel", user=APPROVED, response_url=""):
    payload = {"command": command, "text": text, "user_id": user, "team_id": "T1",
               "channel_id": "D1" if where == "dm" else "C1", "response_url": response_url}
    if where == "thread":
        payload["thread_ts"] = THREAD
    return payload


async def _send_message(adapter, text, where, user=APPROVED):
    await adapter._handle_slack_message(_message(text, where, user), {"team_id": "T1"})
    return adapter.handle_message.await_args.args[0] if adapter.handle_message.await_count else None


async def _send_slash(adapter, payload):
    await adapter._handle_slash_command(payload)
    return adapter.handle_message.await_args.args[0]


@pytest.mark.asyncio
@pytest.mark.parametrize("where, typed, delivered, skill", [
    ("channel", "<@U_BOT> !arxiv q", "/arxiv q", "arxiv"),
    ("dm", "!arxiv q", "/arxiv q", "arxiv"),
    ("thread", "<@U_BOT> !arxiv q", "/arxiv q", "arxiv"),
    ("thread", "!arxiv q", "/arxiv q", "arxiv"),
    ("dm", "!youtube_content q", "/youtube_content q", "youtube-content"),
    ("dm", "!Arxiv@hermesbot q", "/arxiv q", "arxiv"),
])
async def test_typed_bang_skill_loads_it_in_the_same_thread(where, typed, delivered, skill):
    adapter = _adapter()
    event = await _send_message(adapter, typed, where)
    assert (event.text, event.is_command()) == (delivered, True)
    thread = event.source.thread_id
    if where == "thread":
        assert thread == THREAD
    admitted, reply, text = await _gateway(adapter, event)
    assert (admitted, reply, _loaded(text)) == (True, None, {skill})
    assert event.source.thread_id == thread


@pytest.mark.asyncio
@pytest.mark.parametrize("command, text", [
    ("/arxiv", "q"), ("/skill", "arxiv q"), ("/skill", "!arxiv q"), ("/skill", "/arxiv q"),
    ("/hermes", "arxiv q"), ("/hermes", "/arxiv q"), ("/hermes", "skill arxiv q"), ("/pal", "arxiv q"),
    ("/pal", "skill arxiv q"),
])
async def test_slash_spellings_load_the_skill_in_the_same_thread(command, text):
    adapter = _adapter()
    event = await _send_slash(adapter, _slash(command, text, "thread"))
    assert (event.text, event.is_command(), event.source.thread_id) == ("/arxiv q", True, THREAD)
    admitted, reply, agent_text = await _gateway(adapter, event)
    assert (admitted, reply, _loaded(agent_text)) == (True, None, {"arxiv"})


@pytest.mark.asyncio
@pytest.mark.parametrize("command, text, delivered", [
    ("/skill", "", "/commands"), ("/skill", "stop", "/commands"), ("/skill", "STOP now", "/commands"),
    ("/hermes", "skill", "/commands"), ("/skill", "nope q", "/nope q"), ("/hermes", "skill nope", "/nope"),
    ("/hermes", "what broke?", "what broke?"),
])
async def test_slash_text_that_names_no_skill(command, text, delivered):
    event = await _send_slash(_adapter(), _slash(command, text))
    assert event.text == delivered
    assert event.is_command() == delivered.startswith("/")


@pytest.mark.asyncio
@pytest.mark.parametrize("typed, delivered", [
    ("!nope q", "!nope q"), ("! arxiv", "! arxiv"), ("!", "!"), ("!stop", "/stop"),
])
async def test_other_bang_text_is_unchanged(typed, delivered):
    event = await _send_message(_adapter(), typed, "dm")
    assert event.text == delivered
    assert event.is_command() == delivered.startswith("/")


@pytest.mark.asyncio
async def test_unapproved_sender_never_reaches_the_gateway_from_a_channel():
    adapter = _adapter()
    assert await _send_message(adapter, "<@U_BOT> !arxiv q", "channel", STRANGER) is None
    await adapter._handle_slash_command(_slash("/arxiv", "q", "channel", STRANGER))
    adapter.handle_message.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("command, text", [("/arxiv", "q"), ("/skill", "arxiv q"), ("/hermes", "arxiv q")])
async def test_unapproved_dm_slash_loads_no_skill(command, text):
    adapter = _adapter()
    event = await _send_slash(adapter, _slash(command, text, "dm", STRANGER))
    admitted, _reply, agent_text = await _gateway(adapter, event)
    assert (admitted, _loaded(agent_text)) == (False, set())


@pytest.mark.asyncio
@pytest.mark.parametrize("kind, command, text, refused", [
    ("message", None, "!box q", "box"),
    ("message", None, "<@U_BOT> /hermes-agent q", "hermes-agent"),
    ("message", None, "!hermes_agent q", "hermes-agent"),
    ("message", None, "!arxiv /box q", "box"),
    ("message", None, "<@U_BOT> /kit q", "box"),
    ("slash", "/box", "q", "box"),
    ("slash", "/hermes", "box q", "box"),
    ("slash", "/skill", "hermes_agent q", "hermes-agent"),
    ("slash", "/skill", "arxiv /box q", "box"),
    ("slash", "/kit", "q", "box"),
])
async def test_refused_skill_never_loads_from_chat(skills_home, kind, command, text, refused):
    adapter = _adapter()
    if kind == "slash":
        event = await _send_slash(adapter, _slash(command, text, "dm"))
    else:
        event = await _send_message(adapter, text, "dm" if text.startswith("!") else "channel")
    admitted, reply, agent_text = await _gateway(adapter, event)
    assert admitted
    assert reply == t("gateway.skills.command_denied", name=refused)
    assert refused in reply
    assert _loaded(agent_text) == set()
    assert not list(skills_home.glob("rendered-*")), "a refused command ran a skill's inline shell"


@pytest.mark.asyncio
async def test_allowed_skill_still_renders(skills_home):
    adapter = _adapter()
    await _gateway(adapter, await _send_message(adapter, "!arxiv q", "dm"))
    assert (skills_home / "rendered-arxiv").exists()


@pytest_asyncio.fixture
async def response_url(monkeypatch):
    monkeypatch.setattr("plugins.platforms.slack.adapter.aiohttp", aiohttp)
    posts = []

    async def collect(request):
        posts.append(await request.json())
        return web.Response(text="ok")

    app = web.Application()
    app.router.add_post("/response", collect)
    async with TestServer(app) as server:
        yield str(server.make_url("/response")), posts


def _answers(adapter):
    async def answer(event):
        with reply_owner_bound(event):
            await adapter.send(event.source.chat_id, "ANSWER", metadata=_thread_metadata_for_event(event))

    adapter.handle_message = AsyncMock(side_effect=answer)
    return adapter


@pytest.mark.asyncio
@pytest.mark.parametrize("command, text, where", [
    ("/arxiv", "q", "channel"), ("/skill", "arxiv q", "channel"), ("/hermes", "arxiv q", "dm"),
    ("/arxiv", "q", "thread"), ("/hermes", "skill arxiv", "thread"),
])
async def test_skill_slash_answer_is_a_normal_post(response_url, command, text, where):
    url, posts = response_url
    adapter = _answers(_adapter())
    await adapter._handle_slash_command(_slash(command, text, where, response_url=url))
    adapter._app.client.chat_postMessage.assert_awaited_once()
    assert adapter._app.client.chat_postMessage.await_args.kwargs.get("thread_ts") == (
        THREAD if where == "thread" else None)
    assert not [p for p in posts if "ANSWER" in p["text"]]
    if where == "thread":
        assert posts == []
    else:
        hint = adapter.format_message(t("platform.slack.slash.skill_thread_hint", name="arxiv"))
        assert "!arxiv" in hint
        assert posts == [{"response_type": "ephemeral", "replace_original": True, "text": hint}]


@pytest.mark.asyncio
async def test_skill_answer_ignores_an_earlier_unanswered_slash(response_url):
    url, posts = response_url
    adapter = _adapter()
    await adapter._handle_slash_command(_slash("/help", "", response_url=url))
    _answers(adapter)
    await adapter._handle_slash_command(_slash("/arxiv", "q", "thread", response_url=url))
    adapter._app.client.chat_postMessage.assert_awaited_once()
    assert posts == []


@pytest.mark.asyncio
@pytest.mark.parametrize("command, text", [
    ("/box", "q"), ("/hermes", "box q"), ("/skill", "box q"), ("/skill", "nope"), ("/help", ""),
])
async def test_other_slash_answers_stay_ephemeral(response_url, command, text):
    url, posts = response_url
    adapter = _answers(_adapter())
    await adapter._handle_slash_command(_slash(command, text, response_url=url))
    adapter._app.client.chat_postMessage.assert_not_awaited()
    assert [(p["response_type"], p["text"]) for p in posts] == [("ephemeral", "ANSWER")]


@pytest.mark.asyncio
async def test_unapproved_skill_slash_gets_no_hint(response_url):
    url, posts = response_url
    await _answers(_adapter())._handle_slash_command(
        _slash("/arxiv", "q", "dm", STRANGER, response_url=url))
    assert not [p for p in posts if "!arxiv" in p["text"]]


def _hermes_manifest():
    from hermes_cli.commands_platforms import slack_app_manifest
    return slack_app_manifest()


def _bot_manifest():
    from gateway.chat_slack.provider import bot_manifest
    from tui_gateway.chat_install import IdentityProjection
    projection = IdentityProjection(app_name="Pal", display_name="Pal", username="pal",
                                    avatar_ref=None, avatar_bytes=None)
    return bot_manifest(projection, None, "Pal on Slack")


@pytest.mark.parametrize("manifest", [_hermes_manifest, _bot_manifest])
def test_slack_manifest_offers_the_skill_command_within_the_cap(manifest):
    slashes = manifest()["features"]["slash_commands"]
    assert "/skill" in [entry["command"] for entry in slashes]
    assert len(slashes) <= 50


@pytest.mark.asyncio
async def test_typed_skill_of_the_routed_profile_is_recognised(tmp_path):
    from gateway.run import _async_profile_runtime_scope

    other = tmp_path / "other-profile"
    _write_skill(other, "only-there")
    adapter = _adapter()
    assert (await _send_message(adapter, "!only-there q", "dm")).text == "!only-there q"
    adapter = _adapter()
    adapter.gateway_runner = SimpleNamespace(
        _async_profile_scope_for_source=lambda _source: _async_profile_runtime_scope(other))
    assert (await _send_message(adapter, "!only-there q", "dm")).text == "/only-there q"


@pytest.mark.asyncio
async def test_rejected_profile_route_resolves_no_skill():
    from gateway.platforms.helpers import resolve_chat_skill

    adapter = _adapter()
    adapter.gateway_runner = SimpleNamespace()
    source = adapter.build_source(chat_id="D1", chat_type="dm", user_id=APPROVED)
    source.profile_route_rejected = True
    assert await resolve_chat_skill(adapter, "arxiv", source) is None


@pytest.mark.asyncio
async def test_unreadable_bundle_file_neither_breaks_nor_bypasses_skill_commands(skills_home):
    (skills_home / "skill-bundles" / "broken.yaml").write_bytes(b"name: broken\nskills: [\xff]\n")
    for typed, reply, loaded in (("!arxiv q", None, {"arxiv"}),
                                 ("!box q", t("gateway.skills.command_denied", name="box"), set())):
        adapter = _adapter()
        admitted, answer, agent_text = await _gateway(adapter, await _send_message(adapter, typed, "dm"))
        assert (admitted, answer, _loaded(agent_text)) == (True, reply, loaded)


@pytest.mark.parametrize("platform", [Platform.LOCAL, Platform.API_SERVER, Platform.WEBHOOK, Platform.MSGRAPH_WEBHOOK])
def test_non_chat_surfaces_still_load_any_skill(platform):
    from gateway.platforms.event import MessageEvent
    from gateway.session import SessionSource

    runner = _runner(_adapter())
    event = MessageEvent(text="/box q", source=SessionSource(platform=platform, chat_id="c1"))
    assert runner._hm_skill_slash_rewrite(event, event.source, "key", "box") is None
    assert _loaded(event.text) == {"box"}


@pytest.mark.asyncio
async def test_checking_a_bundle_for_excluded_skills_loads_none_of_its_members(skills_home, monkeypatch):
    installed = []
    monkeypatch.setattr("pm.ensure", installed.append)
    (skills_home / "skills" / "box" / "SKILL.md").write_text(
        "---\nname: box\ndescription: desc\ndeps: [ffmpeg]\n---\n\nBODY-box\n", encoding="utf-8")
    (skills_home / "skill-bundles" / "arxiv.yaml").write_text("name: arxiv\nskills: [box]\n", encoding="utf-8")
    adapter = _adapter()
    await _send_message(adapter, "!arxiv q", "dm", user=STRANGER)
    assert installed == []
    adapter = _adapter()
    admitted, reply, text = await _gateway(adapter, await _send_message(adapter, "/kit q", "dm"))
    assert (admitted, reply, _loaded(text)) == (True, t("gateway.skills.command_denied", name="box"), set())
    assert installed == []


@pytest.mark.parametrize("member", ["tools/mailer", "tools:mailer", "himalaya"])
def test_bundle_naming_an_excluded_skill_by_path_or_name_is_refused(skills_home, member):
    from agent.skill_commands import refused_chat_skill

    skill_dir = skills_home / "skills" / "tools" / "mailer"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text("---\nname: himalaya\ndescription: desc\n---\n\nbody\n", encoding="utf-8")
    (skills_home / "skill-bundles" / "post.yaml").write_text(f"name: post\nskills: ['{member}']\n", encoding="utf-8")
    assert refused_chat_skill("post", "", "slack") == "himalaya"
