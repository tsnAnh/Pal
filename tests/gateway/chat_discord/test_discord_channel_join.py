from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from gateway.channel_settings.types import Channel
from gateway.chat_discord.api import DiscordSetupError
from gateway.chat_discord.default_profile import ProfileRoutes
from gateway.profile_routing import parse_profile_routes
from plugins.platforms.discord.adapter_scope_command import PalScopeCommand
from tests.gateway.chat_discord.discord_kit import BOT, route_for
from tests.gateway.chat_discord.fake_discord import GUILD_ID, OWNER_ID
from tui_gateway.contracts.chat_provider import SetupErrorCode
from tests.gateway.chat_discord import test_discord_adapter_personas as personas
from tests.gateway.chat_discord import test_discord_channels_rpc as channels_rpc

OTHER_CHANNEL, THREAD = personas.OTHER_CHANNEL, personas.THREAD
RealChannel, RealThread, guild_message = personas.RealChannel, personas.RealThread, personas.guild_message
rpc, world = channels_rpc.rpc, personas.world


@pytest.fixture(autouse=True)
def real_route_scope(request):
    if "rpc" in request.fixturenames:
        request.getfixturevalue("rpc").kit.provider.routes = ProfileRoutes()


def channel_params(channel_id: str) -> dict:
    return {"level": "channel", "platform": "discord", "space_id": GUILD_ID, "channel_id": channel_id}


def switch(rpc, channel_id: str, on: bool, **extra):
    return rpc.call("chat.channels.set", **channel_params(channel_id), changes={"enabled": on}, **extra)


def shown_on(rpc, channel_id: str) -> tuple[bool, bool]:
    listed = {row["id"]: row for space in rpc.ok("chat.channels.spaces")["spaces"] for row in space["channels"]}
    opened = rpc.ok("chat.channels.get", **channel_params(channel_id))
    return listed[channel_id]["enabled"], opened["effective"]["values"]["enabled"]


def test_turning_a_channel_on_joins_it_and_turning_it_off_leaves(rpc):
    general = rpc.kit.fake.add_channel("general")
    assert shown_on(rpc, general) == (False, False)

    assert "error" not in switch(rpc, general, True)

    assert route_for(BOT, general) in rpc.kit.routes()
    assert rpc.kit.record()["extra_channel_ids"] == [general]
    assert general in rpc.kit.record()["space_webhooks"]
    assert shown_on(rpc, general) == (True, True)

    assert "error" not in switch(rpc, general, False)

    assert route_for(BOT, general) not in rpc.kit.routes()
    assert rpc.kit.record()["extra_channel_ids"] == []
    assert shown_on(rpc, general) == (False, False)


def test_a_channel_another_bot_holds_is_refused_and_nothing_changes(rpc):
    general = rpc.kit.fake.add_channel("general")
    rpc.kit.set_routes([*rpc.kit.routes(), route_for("other", general)])
    routes, revision = rpc.kit.routes(), rpc.store.revision

    error = switch(rpc, general, True)["error"]

    assert error["data"]["reason"] == "channel_taken"
    assert "Another bot" in error["message"]
    assert rpc.kit.routes() == routes and rpc.store.revision == revision
    assert rpc.kit.record()["extra_channel_ids"] == []


def test_a_change_refused_as_stale_does_not_leave_the_channel_joined(rpc):
    general = rpc.kit.fake.add_channel("general")

    error = switch(rpc, general, True, expected_revision=41)["error"]

    assert error["data"]["reason"] == "stale_revision"
    assert route_for(BOT, general) not in rpc.kit.routes()
    assert rpc.kit.record()["extra_channel_ids"] == []


def test_a_channel_bound_by_hand_stays_bound_when_switched_on(rpc):
    general = rpc.kit.fake.add_channel("general")
    rpc.kit.set_routes([*rpc.kit.routes(), route_for(BOT, general)])
    rpc.kit.provider.records.update_app(BOT, GUILD_ID, extra_channel_ids=[general])
    routes = rpc.kit.routes()

    assert "error" not in switch(rpc, general, True)

    assert rpc.kit.routes() == routes and rpc.kit.record()["extra_channel_ids"] == [general]


def test_slack_channels_are_only_saved(rpc, monkeypatch):
    def forbidden(*_args, **_kwargs):
        raise AssertionError("Slack settings must not join or leave")

    monkeypatch.setattr(rpc.kit.provider, "join_space", forbidden)
    monkeypatch.setattr(rpc.kit.provider, "leave_space", forbidden)
    scope = {"level": "channel", "platform": "slack", "space_id": GUILD_ID, "channel_id": "C1"}

    body = rpc.ok("chat.channels.set", **scope, changes={"enabled": True})

    assert body["effective"]["values"]["enabled"] is True
    assert rpc.store.get(Channel("slack", GUILD_ID, "C1")).enabled is True


@pytest.mark.asyncio
async def test_a_joined_channel_answers_only_when_tagged(world):
    world.monkeypatch.setenv("DISCORD_AUTO_THREAD", "false")
    general = world.join_channel()

    await world.adapter._handle_message(guild_message(world.channels[general]))
    world.adapter.handle_message.assert_not_awaited()

    me = world.adapter._client.user
    await world.adapter._handle_message(
        guild_message(world.channels[general], content=f"<@{me.id}> hi", mentions=[me]))
    world.adapter.handle_message.assert_awaited_once()


class Refused(Exception):
    status = 403

    def __init__(self, code: int = 50001):
        super().__init__(f"403 Forbidden (error code: {code}): Missing Access")
        self.code = code
        self.response = SimpleNamespace(status=403, headers={"X-RateLimit-Reset-After": "0.01"})


class RefusingChannel(RealChannel):
    def __init__(self, channel_id: str):
        super().__init__(channel_id)
        self.attempts = 0

    async def send(self, content=None, **kwargs):
        self.attempts += 1
        raise Refused()


@pytest.fixture
def pal_chat(monkeypatch):
    posted: list[str] = []

    def deliver(_home, chat_id, text, **kwargs):
        posted.append(kwargs["cron_delivery"]["text"])

    monkeypatch.setattr("gateway.initiative.chat.bot_chat_id", lambda _home: "bot-chat")
    monkeypatch.setattr("gateway.session_cron.deliver_to_local_chat", deliver)
    return posted


@pytest.mark.asyncio
async def test_a_refused_reply_reaches_the_owner_in_pal_once_per_channel_and_never_discord(world, pal_chat):
    channel = world.channels[OTHER_CHANNEL] = RefusingChannel(OTHER_CHANNEL)

    first = await world.adapter._send_with_retry(OTHER_CHANNEL, "the answer", metadata={"notify": True})

    assert first.success is False and first.error_kind == "forbidden"
    assert channel.attempts == 1
    [notice] = pal_chat
    assert "View Channel" in notice and "Send Messages" in notice and "the answer" in notice
    assert OTHER_CHANNEL not in notice

    await world.adapter._send_with_retry(OTHER_CHANNEL, "another answer", metadata={"notify": True})

    assert channel.attempts == 2 and len(pal_chat) == 1


@pytest.mark.asyncio
async def test_a_refusal_after_the_channel_worked_again_is_reported_again(world, pal_chat):
    broken = RefusingChannel(OTHER_CHANNEL)
    world.channels[OTHER_CHANNEL] = broken
    await world.adapter.send(OTHER_CHANNEL, "one", metadata={"notify": True})

    world.channels[OTHER_CHANNEL] = RealChannel(OTHER_CHANNEL)
    await world.adapter.send(OTHER_CHANNEL, "two", metadata={"notify": True})
    world.channels[OTHER_CHANNEL] = broken
    await world.adapter.send(OTHER_CHANNEL, "three", metadata={"notify": True})

    assert len(pal_chat) == 2


@pytest.mark.asyncio
async def test_a_notice_that_could_not_be_saved_is_tried_again(world, monkeypatch):
    answers = ["gateway not ready", None]
    posted = []

    def deliver(_home, _chat_id, text, **_kwargs):
        posted.append(text)
        return answers.pop(0)

    monkeypatch.setattr("gateway.initiative.chat.bot_chat_id", lambda _home: "bot-chat")
    monkeypatch.setattr("gateway.session_cron.deliver_to_local_chat", deliver)
    world.channels[OTHER_CHANNEL] = RefusingChannel(OTHER_CHANNEL)

    for text in ("one", "two", "three"):
        await world.adapter.send(OTHER_CHANNEL, text, metadata={"notify": True})

    assert len(posted) == 2


async def run_typing(world, monkeypatch, status: int, ticks: int) -> tuple[list[int], list[float]]:
    calls: list[int] = []
    waits: list[float] = []
    real_sleep = asyncio.sleep

    class Failure(Refused):
        def __init__(self):
            super().__init__()
            self.status = self.response.status = status

    async def request(_route):
        calls.append(1)
        if len(calls) >= 3:
            raise asyncio.CancelledError
        raise Failure()

    async def record_wait(seconds):
        waits.append(seconds)
        await real_sleep(0)

    world.adapter._client.http = SimpleNamespace(request=request)
    monkeypatch.setattr("plugins.platforms.discord.adapter.discord.http.Route",
                        lambda *a, **k: None, raising=False)
    monkeypatch.setattr("plugins.platforms.discord.adapter.asyncio.sleep", record_wait)
    for _ in range(ticks):
        await world.adapter.send_typing(OTHER_CHANNEL)
        if task := world.adapter._typing_tasks.get(OTHER_CHANNEL):
            await asyncio.wait([task], timeout=5)
    return calls, waits


@pytest.mark.asyncio
async def test_a_refused_typing_call_is_made_once_and_tells_the_owner_once(world, monkeypatch, pal_chat, caplog):
    thread_without(world, OTHER_CHANNEL, send_messages_in_threads=False)

    calls, waits = await run_typing(world, monkeypatch, 403, ticks=3)

    assert len(calls) == 1 and waits == []
    [notice] = pal_chat
    assert "typing" in notice and "Send Messages" in notice
    assert "refused" in caplog.text and "50001" in caplog.text and "rate-limited" not in caplog.text


@pytest.mark.asyncio
async def test_typing_is_tried_again_in_the_next_turn(world, monkeypatch, pal_chat):
    calls, _ = await run_typing(world, monkeypatch, 403, ticks=1)
    await world.adapter.stop_typing(OTHER_CHANNEL)
    await world.adapter.send_typing(OTHER_CHANNEL)
    await asyncio.wait([world.adapter._typing_tasks[OTHER_CHANNEL]], timeout=5)

    assert len(calls) == 2 and len(pal_chat) == 1


@pytest.mark.asyncio
async def test_a_rate_limited_typing_call_still_waits_and_retries(world, monkeypatch, pal_chat):
    calls, waits = await run_typing(world, monkeypatch, 429, ticks=1)

    assert len(calls) == 3 and waits == [1.0, 1.0] and pal_chat == []


@pytest.mark.asyncio
async def test_a_typing_notice_does_not_swallow_the_refused_reply(world, monkeypatch, pal_chat):
    await run_typing(world, monkeypatch, 403, ticks=1)
    world.channels[OTHER_CHANNEL] = RefusingChannel(OTHER_CHANNEL)

    await world.adapter.send(OTHER_CHANNEL, "the answer", metadata={"notify": True})

    assert len(pal_chat) == 2 and "the answer" in pal_chat[1]


def scope_call(channel):
    sent: list[str] = []

    async def send_message(text, **_kwargs):
        sent.append(text)

    return SimpleNamespace(
        channel=channel, channel_id=channel.id, guild=SimpleNamespace(id=GUILD_ID), guild_id=int(GUILD_ID),
        user=SimpleNamespace(id=int(OWNER_ID), roles=[]), command=SimpleNamespace(name="pal-scope"),
        response=SimpleNamespace(send_message=send_message)), sent


def thread_without(world, parent_id: str, **permissions) -> RealThread:
    parent = world.channels.setdefault(parent_id, RealChannel(parent_id))
    thread = RealThread(THREAD, parent)
    thread.guild = SimpleNamespace(me=object(), name="Server", id=int(GUILD_ID))
    granted = {"view_channel": True, "send_messages_in_threads": True, **permissions}
    thread.permissions_for = lambda _me: SimpleNamespace(**granted)
    return thread


@pytest.mark.asyncio
@pytest.mark.parametrize("action", ["add", "show"])
async def test_pal_scope_names_the_answering_bot_and_says_when_it_cannot_post(world, action):
    world.adapter._check_slash_authorization = _allow
    call, sent = scope_call(thread_without(world, OTHER_CHANNEL, send_messages_in_threads=False))

    await getattr(PalScopeCommand(world.adapter), action)(call)

    assert "Pal answers here." in sent[0]
    assert "can't post" in sent[0] and "Send Messages in Threads" in sent[0]


@pytest.mark.asyncio
async def test_pal_scope_names_the_bot_that_joined_the_channel(world):
    general = world.join_channel()
    world.runner.config.profile_routes = parse_profile_routes(world.kit.routes())
    world.adapter._check_slash_authorization = _allow
    call, sent = scope_call(thread_without(world, general, send_messages_in_threads=False))

    await PalScopeCommand(world.adapter).show(call)

    assert "Pal Helper answers here." in sent[0] and "can't post" not in sent[0]
    assert "typing" in sent[0] and "Send Messages in Threads" in sent[0]


async def _allow(*_args, **_kwargs):
    return True


def unreachable(*_args):
    raise DiscordSetupError(SetupErrorCode.provider_unreachable, "unreachable")


def test_a_failed_switch_off_changes_nothing_and_can_be_tried_again(rpc, monkeypatch):
    general = rpc.kit.fake.add_channel("general")
    switch(rpc, general, True)
    routes, revision = rpc.kit.routes(), rpc.store.revision
    monkeypatch.setattr(rpc.kit.provider, "_delete_remote_webhook", unreachable)

    assert switch(rpc, general, False)["error"]["data"]["reason"] == "provider_failed"

    assert rpc.kit.routes() == routes and rpc.store.revision == revision
    assert shown_on(rpc, general) == (True, True)
    monkeypatch.undo()
    assert rpc.kit.record()["extra_channel_ids"] == [general]


def test_switching_on_restores_a_missing_route(rpc):
    general = rpc.kit.fake.add_channel("general")
    switch(rpc, general, True)
    rpc.kit.set_routes([route for route in rpc.kit.routes() if route["chat_id"] != general])

    assert "error" not in switch(rpc, general, True)

    assert route_for(BOT, general) in rpc.kit.routes()


def test_a_stale_switch_off_leaves_the_channel_joined(rpc):
    general = rpc.kit.fake.add_channel("general")
    switch(rpc, general, True)

    assert switch(rpc, general, False, expected_revision=41)["error"]["data"]["reason"] == "stale_revision"

    assert route_for(BOT, general) in rpc.kit.routes()
    assert rpc.kit.record()["extra_channel_ids"] == [general]


def test_a_route_written_by_hand_for_this_bot_counts_as_joined(rpc):
    general = rpc.kit.fake.add_channel("general")
    by_hand = {"name": "my-general", "platform": "discord", "chat_id": general, "profile": BOT}
    rpc.kit.set_routes([*rpc.kit.routes(), by_hand])
    assert shown_on(rpc, general) == (True, True)

    assert "error" not in switch(rpc, general, True)
    assert rpc.kit.record()["extra_channel_ids"] == [general]

    assert "error" not in switch(rpc, general, False)
    assert [route for route in rpc.kit.routes() if route["chat_id"] == general] == []
    assert shown_on(rpc, general) == (False, False)


def test_a_route_written_by_hand_can_be_switched_off_without_being_switched_on(rpc):
    general = rpc.kit.fake.add_channel("general")
    rpc.kit.set_routes([*rpc.kit.routes(), {"name": "my-general", "platform": "discord", "chat_id": general,
                                            "profile": BOT}])

    assert "error" not in switch(rpc, general, False)

    assert [route for route in rpc.kit.routes() if route["chat_id"] == general] == []


@pytest.mark.asyncio
async def test_a_refused_voice_reply_reaches_the_owner(world, pal_chat, monkeypatch, tmp_path):
    audio = tmp_path / "reply.ogg"
    audio.write_bytes(b"not really audio")

    async def no_voice_message(_path):
        return None

    monkeypatch.setattr(world.adapter, "_ogg_opus_voice_payload", no_voice_message)
    world.channels[OTHER_CHANNEL] = RefusingChannel(OTHER_CHANNEL)

    result = await world.adapter.send_voice(OTHER_CHANNEL, str(audio), metadata={"notify": True})

    assert result.error_kind == "forbidden"
    [notice] = pal_chat
    assert "reply.ogg" in notice


@pytest.mark.asyncio
async def test_a_refused_forum_file_reaches_the_owner(world, pal_chat, monkeypatch, tmp_path):
    document = tmp_path / "report.txt"
    document.write_text("result")

    async def create_thread(**_kwargs):
        raise Refused()

    channel = world.channels[OTHER_CHANNEL] = RealChannel(OTHER_CHANNEL)
    channel.create_thread = create_thread
    monkeypatch.setattr(world.adapter, "_is_forum_parent", lambda _channel: True)

    result = await world.adapter.send_image_file(OTHER_CHANNEL, str(document), metadata={"notify": True})

    assert result.error_kind == "forbidden"
    [notice] = pal_chat
    assert "report.txt" in notice
