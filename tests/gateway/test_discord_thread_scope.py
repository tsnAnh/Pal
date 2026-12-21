from __future__ import annotations

import itertools
import os
import time
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import hermes_yaml as yaml
import pytest

import plugins.platforms.discord.adapter as discord_platform
from gateway.audience import Audience
from gateway.chat_discord.runtime import DiscordBots
from gateway.config import Platform, PlatformConfig, load_gateway_config
from plugins.platforms.discord.adapter import DiscordAdapter
from tests.gateway.channel_settings.helpers import enable_only

GUILD = 500
PARENT = 100
LISTED = 101
SIBLING = 102
PAUSED = 103
OPEN = 104
OPEN_PARENT = 300
OTHER = 200
BOT_ID = 999
OWNER = 7
ALLOWED = 42
STRANGER = 66
_IDS = itertools.count(1000)
_WRITES = itertools.count()


class FakeDM:
    pass


class FakeChannel:
    def __init__(self, channel_id: int, name: str = "general"):
        self.id = channel_id
        self.name = name
        self.guild = SimpleNamespace(id=GUILD, name="Pal Server")
        self.topic = None
        self.threads = []

    def history(self, **_kwargs):
        async def _iter():
            return
            yield
        return _iter()


class FakeThread(FakeChannel):
    def __init__(self, channel_id: int, parent: FakeChannel):
        super().__init__(channel_id, name=f"thread-{channel_id}")
        self.parent = parent
        self.parent_id = parent.id


class StubRecords:
    def apps(self):
        return [{"bot": "default", "owner_id": str(OWNER), "webhook_id": "1", "channel_id": "9001"}]


def thread_config(**overrides):
    threads = {
        str(LISTED): {"parent_id": str(PARENT), "guild_id": str(GUILD), "name": "release-chat"},
        str(PAUSED): {"parent_id": str(PARENT), "guild_id": str(GUILD), "replies": False},
        str(OPEN): {"parent_id": str(OPEN_PARENT), "guild_id": str(GUILD), "audience": "everyone"},
    }
    for thread_id, changes in overrides.items():
        threads[str(thread_id)] = {**threads[str(thread_id)], **changes}
    return threads


def build_adapter(monkeypatch, threads):
    monkeypatch.setattr(discord_platform.discord, "DMChannel", FakeDM, raising=False)
    monkeypatch.setattr(discord_platform.discord, "Thread", FakeThread, raising=False)
    for var in ("DISCORD_AUTO_THREAD", "DISCORD_THREAD_REQUIRE_MENTION", "DISCORD_IGNORED_CHANNELS",
                "DISCORD_ALLOW_BOTS", "DISCORD_ALLOWED_USERS", "DISCORD_ALLOW_ALL_USERS", "GATEWAY_ALLOW_ALL_USERS"):
        monkeypatch.delenv(var, raising=False)
    adapter = DiscordAdapter(PlatformConfig(enabled=True, token="fake-token", extra={"threads": threads}))
    return wire(adapter)


def wire(adapter):
    adapter._client = SimpleNamespace(user=SimpleNamespace(id=BOT_ID, bot=True), get_guild=lambda _gid: None)
    adapter._ready_event.set()
    adapter._text_batch_delay_seconds = 0
    adapter.handle_message = AsyncMock()
    adapter._allowed_user_ids = {str(OWNER), str(ALLOWED)}
    adapter._discord_bots = DiscordBots(records=StubRecords())
    adapter._pending_access = Mock()
    adapter._auto_create_thread = AsyncMock(side_effect=lambda message: FakeThread(next(_IDS), message.channel))
    return adapter


@pytest.fixture
def adapter(monkeypatch):
    return build_adapter(monkeypatch, thread_config())


parent = FakeChannel(PARENT, "releases")
open_parent = FakeChannel(OPEN_PARENT, "lobby")
other = FakeChannel(OTHER, "random")


def message(channel, *, author=ALLOWED, mention=True, text="ship it"):
    content = f"<@{BOT_ID}> {text}" if mention else text
    return SimpleNamespace(
        id=next(_IDS), content=content, mentions=[], attachments=[], reference=None,
        created_at=datetime.now(UTC), channel=channel, guild=SimpleNamespace(id=GUILD), webhook_id=None,
        author=SimpleNamespace(id=author, display_name=f"user-{author}", name=f"user-{author}", bot=False),
        type=discord_platform.discord.MessageType.default)


def dispatched_source(adapter):
    adapter.handle_message.assert_awaited_once()
    return adapter.handle_message.await_args.args[0].source


@pytest.mark.asyncio
async def test_sibling_thread_under_a_fenced_parent_is_dropped(adapter):
    assert await adapter._dispatch_discord_message(message(FakeThread(SIBLING, parent))) is False
    adapter.handle_message.assert_not_awaited()


@pytest.mark.asyncio
async def test_fenced_parent_channel_itself_is_dropped_without_an_auto_thread(adapter):
    assert await adapter._dispatch_discord_message(message(parent)) is False
    adapter._auto_create_thread.assert_not_awaited()
    adapter.handle_message.assert_not_awaited()
    adapter._pending_access.record.assert_not_called()


@pytest.mark.asyncio
async def test_unfenced_channel_still_auto_threads_a_mention(adapter):
    assert await adapter._dispatch_discord_message(message(other)) is True
    adapter._auto_create_thread.assert_awaited_once()
    assert dispatched_source(adapter).chat_type == "thread"


@pytest.mark.asyncio
async def test_paused_thread_is_ignored_fully(adapter):
    for author in (ALLOWED, STRANGER):
        assert await adapter._dispatch_discord_message(message(FakeThread(PAUSED, parent), author=author)) is False
    adapter.handle_message.assert_not_awaited()
    adapter._pending_access.record.assert_not_called()
    assert str(PAUSED) not in adapter._threads


@pytest.mark.asyncio
async def test_listed_thread_without_require_mention_answers_every_message(monkeypatch):
    adapter = build_adapter(monkeypatch, thread_config(**{str(LISTED): {"require_mention": False}}))
    assert await adapter._dispatch_discord_message(message(FakeThread(LISTED, parent), mention=False)) is True
    assert dispatched_source(adapter).thread_id == str(LISTED)


@pytest.mark.asyncio
async def test_listed_thread_with_require_mention_needs_a_mention_every_time(adapter):
    thread = FakeThread(LISTED, parent)
    await adapter._threads.mark_async(str(LISTED))
    assert await adapter._dispatch_discord_message(message(thread, mention=False)) is False
    adapter.handle_message.assert_not_awaited()
    assert await adapter._dispatch_discord_message(message(thread)) is True
    adapter.handle_message.assert_awaited_once()


@pytest.mark.asyncio
async def test_owner_audience_admits_the_pal_owner_only(monkeypatch):
    adapter = build_adapter(monkeypatch, thread_config(**{str(LISTED): {"audience": "owner"}}))
    thread = FakeThread(LISTED, parent)
    assert await adapter._dispatch_discord_message(message(thread, author=ALLOWED)) is False
    assert await adapter._dispatch_discord_message(message(thread, author=STRANGER)) is False
    adapter.handle_message.assert_not_awaited()
    adapter._pending_access.record.assert_not_called()
    assert await adapter._dispatch_discord_message(message(thread, author=OWNER)) is True
    assert dispatched_source(adapter).user_id == str(OWNER)


@pytest.mark.asyncio
async def test_everyone_audience_admits_a_stranger_as_a_member_there_only(adapter):
    assert await adapter._dispatch_discord_message(message(FakeThread(OPEN, open_parent), author=STRANGER)) is True
    source = dispatched_source(adapter)
    assert source.audience is Audience.MEMBER
    facts = source._sender_facts
    assert (facts.user_id, facts.scope_id, facts.same_scope, facts.is_bot) == (str(STRANGER), str(GUILD), True, False)

    adapter.handle_message.reset_mock()
    assert await adapter._dispatch_discord_message(message(other, author=STRANGER)) is False
    adapter.handle_message.assert_not_awaited()
    adapter._pending_access.record.assert_called_once()


@pytest.mark.asyncio
async def test_everyone_audience_keeps_allowlisted_users_in_the_owner_lane(adapter):
    assert await adapter._dispatch_discord_message(message(FakeThread(OPEN, open_parent))) is True
    source = dispatched_source(adapter)
    assert source.audience is Audience.OWNER and getattr(source, "_sender_facts", None) is None


@pytest.mark.asyncio
async def test_listed_thread_passes_a_channel_allowlist_that_names_another_channel(adapter):
    enable_only("discord", str(OTHER))
    assert await adapter._dispatch_discord_message(message(FakeThread(LISTED, parent))) is True
    adapter.handle_message.assert_awaited_once()


@pytest.mark.asyncio
async def test_ignored_channels_still_beat_a_listed_thread(adapter, monkeypatch):
    monkeypatch.setenv("DISCORD_IGNORED_CHANNELS", str(PARENT))
    assert await adapter._dispatch_discord_message(message(FakeThread(LISTED, parent))) is False


@pytest.mark.asyncio
async def test_recovered_and_backfilled_sibling_messages_are_not_dispatched(adapter):
    sibling = message(FakeThread(SIBLING, parent))
    assert await adapter._should_backfill_discord_message(sibling) is False
    assert await adapter._dispatch_recovered_message(sibling) is False
    adapter.handle_message.assert_not_awaited()
    assert await adapter._dispatch_recovered_message(message(FakeThread(LISTED, parent))) is True
    channels = adapter._missed_message_backfill_channels()
    assert str(LISTED) in channels and str(PAUSED) not in channels


def interaction(channel, *, user=ALLOWED, command="status"):
    return SimpleNamespace(
        channel=channel, channel_id=channel.id, guild=SimpleNamespace(id=GUILD), guild_id=GUILD,
        user=SimpleNamespace(id=user, roles=[]), command=SimpleNamespace(qualified_name=command, name=command))


def test_slash_commands_are_refused_in_fenced_places_and_follow_auth_in_listed_threads(adapter, monkeypatch):
    assert adapter._evaluate_slash_authorization(interaction(parent))[0] is False
    assert adapter._evaluate_slash_authorization(interaction(FakeThread(SIBLING, parent)))[0] is False
    assert adapter._evaluate_slash_authorization(interaction(FakeThread(PAUSED, parent)))[0] is False
    assert adapter._evaluate_slash_authorization(interaction(FakeThread(LISTED, parent))) == (True, None)
    assert adapter._evaluate_slash_authorization(interaction(FakeThread(LISTED, parent), user=STRANGER))[0] is False
    assert adapter._evaluate_slash_authorization(interaction(other)) == (True, None)
    from plugins.platforms.discord import adapter_thread_scope
    monkeypatch.setattr(adapter_thread_scope, "FENCED_PLACE_SLASH_COMMANDS", frozenset({"status"}))
    assert adapter._evaluate_slash_authorization(interaction(parent)) == (True, None)
    assert adapter._evaluate_slash_authorization(interaction(parent, command="model"))[0] is False


def test_slash_in_an_owner_thread_admits_the_owner_only(monkeypatch):
    adapter = build_adapter(monkeypatch, thread_config(**{str(LISTED): {"audience": "owner"}}))
    thread = FakeThread(LISTED, parent)
    assert adapter._evaluate_slash_authorization(interaction(thread))[0] is False
    assert adapter._evaluate_slash_authorization(interaction(thread, user=OWNER)) == (True, None)


@pytest.mark.asyncio
async def test_component_clicks_in_fenced_places_are_refused(adapter):
    channel = SimpleNamespace(send=AsyncMock(return_value=SimpleNamespace(id=1)))
    adapter._client.get_channel = lambda _chat_id: channel
    result = await adapter.send_slash_confirm(
        chat_id=str(LISTED), title="Reload", message="Reload?", session_key="discord:x", confirm_id="c1")
    assert result.success is True
    view = channel.send.call_args.kwargs["view"]
    assert view._check_auth(interaction(FakeThread(SIBLING, parent))) is False
    assert view._check_auth(interaction(parent)) is False
    assert view._check_auth(interaction(FakeThread(LISTED, parent))) is True
    assert view._check_auth(interaction(other)) is True


def write_config(home, threads):
    doc = {"platforms": {"discord": {"enabled": True}}, "discord": {"allow_from": [str(ALLOWED)], "threads": threads}}
    path = home / "config.yaml"
    path.write_text(yaml.safe_dump(doc), encoding="utf-8")
    stamp = time.time_ns() - 10_000_000_000 + next(_WRITES) * 1_000_000
    os.utime(path, ns=(stamp, stamp))


@pytest.mark.asyncio
async def test_editing_threads_in_config_applies_to_the_next_message_without_reconnect(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    for var in ("DISCORD_ALLOWED_USERS", "HERMES_BRIDGED_DISCORD_ALLOWED_USERS"):
        monkeypatch.setenv(var, "")
        monkeypatch.delenv(var)
    monkeypatch.setattr(discord_platform.discord, "DMChannel", FakeDM, raising=False)
    monkeypatch.setattr(discord_platform.discord, "Thread", FakeThread, raising=False)
    write_config(tmp_path, {})
    adapter = wire(DiscordAdapter(load_gateway_config().platforms[Platform.DISCORD]))
    adapter._mark_live_gate_baseline()
    assert await adapter._dispatch_discord_message(message(FakeThread(SIBLING, parent))) is True
    write_config(tmp_path, {str(LISTED): {"parent_id": str(PARENT), "guild_id": str(GUILD)}})
    assert await adapter._dispatch_discord_message(message(FakeThread(SIBLING, parent))) is False
    assert await adapter._dispatch_discord_message(message(FakeThread(LISTED, parent))) is True


@pytest.mark.asyncio
async def test_malformed_thread_config_never_breaks_ingress(monkeypatch):
    adapter = build_adapter(monkeypatch, {"abc": {"parent_id": str(PARENT)}, str(LISTED): "oops",
                                          str(SIBLING): {"parent_id": str(PARENT), "audience": "nobody"}})
    assert await adapter._dispatch_discord_message(message(FakeThread(SIBLING, parent))) is True
