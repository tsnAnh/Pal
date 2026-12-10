"""Tests for Discord ignored_channels and no_thread_channels config."""

from types import SimpleNamespace
from datetime import datetime, timezone, UTC
from unittest.mock import AsyncMock, MagicMock
import sys

import pytest

from gateway.config import PlatformConfig


def _ensure_discord_mock():
    """Install a mock discord module when discord.py isn't available."""
    if "discord" in sys.modules and hasattr(sys.modules["discord"], "__file__"):
        return

    discord_mod = MagicMock()
    discord_mod.Intents.default.return_value = MagicMock()
    discord_mod.Client = MagicMock
    discord_mod.File = MagicMock
    discord_mod.DMChannel = type("DMChannel", (), {})
    discord_mod.Thread = type("Thread", (), {})
    discord_mod.ForumChannel = type("ForumChannel", (), {})
    discord_mod.ui = SimpleNamespace(View=object, button=lambda *a, **k: (lambda fn: fn), Button=object)
    discord_mod.ButtonStyle = SimpleNamespace(success=1, primary=2, secondary=2, danger=3, green=1, grey=2, blurple=2, red=3)
    discord_mod.Color = SimpleNamespace(orange=lambda: 1, green=lambda: 2, blue=lambda: 3, red=lambda: 4, purple=lambda: 5)
    discord_mod.Interaction = object
    discord_mod.Embed = MagicMock
    discord_mod.app_commands = SimpleNamespace(
        describe=lambda **kwargs: (lambda fn: fn),
        choices=lambda **kwargs: (lambda fn: fn),
        Choice=lambda **kwargs: SimpleNamespace(**kwargs),
    )

    ext_mod = MagicMock()
    commands_mod = MagicMock()
    commands_mod.Bot = MagicMock
    ext_mod.commands = commands_mod

    sys.modules.setdefault("discord", discord_mod)
    sys.modules.setdefault("discord.ext", ext_mod)
    sys.modules.setdefault("discord.ext.commands", commands_mod)


_ensure_discord_mock()

import plugins.platforms.discord.adapter as discord_platform
from plugins.platforms.discord.adapter import DiscordAdapter
from tests.gateway.channel_settings.helpers import configure


class FakeDMChannel:
    def __init__(self, channel_id: int = 1, name: str = "dm"):
        self.id = channel_id
        self.name = name


class FakeTextChannel:
    def __init__(self, channel_id: int = 1, name: str = "general", guild_name: str = "Hermes Server"):
        self.id = channel_id
        self.name = name
        self.guild = SimpleNamespace(name=guild_name)
        self.topic = None


class FakeThread:
    def __init__(self, channel_id: int = 1, name: str = "thread", parent=None, guild_name: str = "Hermes Server"):
        self.id = channel_id
        self.name = name
        self.parent = parent
        self.parent_id = getattr(parent, "id", None)
        self.guild = getattr(parent, "guild", None) or SimpleNamespace(name=guild_name)
        self.topic = None


@pytest.fixture
def adapter(monkeypatch):
    monkeypatch.setattr(discord_platform.discord, "DMChannel", FakeDMChannel, raising=False)
    monkeypatch.setattr(discord_platform.discord, "Thread", FakeThread, raising=False)

    config = PlatformConfig(enabled=True, token="fake-token")
    adapter = DiscordAdapter(config)
    adapter._client = SimpleNamespace(user=SimpleNamespace(id=999))
    adapter._text_batch_delay_seconds = 0  # disable batching for tests
    adapter.handle_message = AsyncMock()
    return adapter


def make_message(*, channel, content: str, mentions=None):
    author = SimpleNamespace(id=42, display_name="TestUser", name="TestUser")
    return SimpleNamespace(
        id=123,
        content=content,
        mentions=list(mentions or []),
        attachments=[],
        reference=None,
        created_at=datetime.now(UTC),
        channel=channel,
        author=author,
    )


# ── ignored_channels ─────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_ignored_channel_blocks_even_with_mention(adapter, monkeypatch):
    """Ignored channels take priority — even @mentions are dropped."""
    configure("discord", mode="mention")
    monkeypatch.setenv("DISCORD_IGNORED_CHANNELS", "500")

    bot_user = adapter._client.user
    message = make_message(
        channel=FakeTextChannel(channel_id=500),
        content=f"<@{bot_user.id}> hello",
        mentions=[bot_user],
    )
    await adapter._handle_message(message)

    adapter.handle_message.assert_not_awaited()


@pytest.mark.asyncio
async def test_non_ignored_channel_processes_normally(adapter, monkeypatch):
    """Channels not in the ignored list process normally."""
    configure("discord", mode="free")
    monkeypatch.setenv("DISCORD_IGNORED_CHANNELS", "500,600")

    # Stub auto-thread creation so this test focuses on ignored-channel
    # routing only — auto-thread failures now correctly skip agent invocation
    # (#20243), which would otherwise mask the assertion below.
    adapter._auto_create_thread = AsyncMock(return_value=FakeThread(channel_id=999))

    message = make_message(channel=FakeTextChannel(channel_id=700), content="hello")
    await adapter._handle_message(message)

    adapter.handle_message.assert_awaited_once()


@pytest.mark.asyncio
async def test_ignored_channels_empty_string_ignores_nothing(adapter, monkeypatch):
    """Empty DISCORD_IGNORED_CHANNELS means nothing is ignored."""
    configure("discord", mode="free")
    monkeypatch.setenv("DISCORD_IGNORED_CHANNELS", "")

    # Stub auto-thread creation so this test focuses on ignored-channel
    # routing only — auto-thread failures now correctly skip agent invocation
    # (#20243), which would otherwise mask the assertion below.
    adapter._auto_create_thread = AsyncMock(return_value=FakeThread(channel_id=999))

    message = make_message(channel=FakeTextChannel(channel_id=500), content="hello")
    await adapter._handle_message(message)

    adapter.handle_message.assert_awaited_once()


# ── no_thread_channels ───────────────────────────────────────────────


@pytest.mark.asyncio
async def test_no_thread_channel_skips_auto_thread(adapter, monkeypatch):
    """Channels in no_thread_channels should not auto-create threads."""
    configure("discord", mode="free")
    monkeypatch.setenv("DISCORD_NO_THREAD_CHANNELS", "800")
    monkeypatch.delenv("DISCORD_AUTO_THREAD", raising=False)
    monkeypatch.delenv("DISCORD_IGNORED_CHANNELS", raising=False)

    adapter._auto_create_thread = AsyncMock(return_value=FakeThread(channel_id=999))

    message = make_message(channel=FakeTextChannel(channel_id=800), content="hello")
    await adapter._handle_message(message)

    adapter._auto_create_thread.assert_not_awaited()
    adapter.handle_message.assert_awaited_once()
    event = adapter.handle_message.await_args.args[0]
    assert event.source.chat_type == "group"


# ── auto-thread failure must not silently fall back to inline (#20243) ──


@pytest.mark.asyncio
async def test_auto_thread_failure_skips_agent_and_notifies_user(adapter, monkeypatch):
    """Auto-thread creation failure must not trigger an inline parent-channel reply.

    Before #20243, ``effective_channel = auto_threaded_channel or message.channel``
    silently routed the response back to the parent channel when thread creation
    failed, breaking thread-first Discord workflows. The fix surfaces a short
    visible error to the parent channel and skips agent invocation entirely so
    the user can retry.
    """
    configure("discord", mode="free")
    monkeypatch.setenv("DISCORD_AUTO_THREAD", "true")
    monkeypatch.setenv("DISCORD_FREE_RESPONSE_AUTO_THREAD", "true")
    monkeypatch.delenv("DISCORD_NO_THREAD_CHANNELS", raising=False)
    monkeypatch.delenv("DISCORD_IGNORED_CHANNELS", raising=False)

    adapter._auto_create_thread = AsyncMock(return_value=None)

    channel = FakeTextChannel(channel_id=800)
    channel.send = AsyncMock()
    message = make_message(channel=channel, content="hello")
    await adapter._handle_message(message)

    adapter._auto_create_thread.assert_awaited_once()
    # Agent must NOT be invoked when the routing target failed.
    adapter.handle_message.assert_not_awaited()
    # User gets a visible explanation in the parent channel instead of a silent
    # inline reply.
    channel.send.assert_awaited_once()


# ── config.py bridging ───────────────────────────────────────────────


def test_config_bridges_ignored_channels(monkeypatch, tmp_path):
    """gateway/config.py bridges discord.ignored_channels to env var."""
    import hermes_yaml as yaml
    config_file = tmp_path / "config.yaml"
    config_file.write_text(yaml.safe_dump({
        "discord": {
            "ignored_channels": ["111", "222"],
        },
    }))
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    # Use setenv (not delenv) so monkeypatch registers cleanup even when
    # the var doesn't exist yet — load_gateway_config will overwrite it.
    monkeypatch.setenv("DISCORD_IGNORED_CHANNELS", "")

    from gateway.config import load_gateway_config
    load_gateway_config()

    import os
    assert os.getenv("DISCORD_IGNORED_CHANNELS") == "111,222"




# ── per-channel settings (enabled, mode) ─────────────────────────────


def _general(message_guild_id=None, *, mention=False, channel_id=300):
    bot = SimpleNamespace(id=999)
    message = make_message(
        channel=FakeTextChannel(channel_id=channel_id, name="general"),
        content=f"<@{bot.id}> hello" if mention else "hello", mentions=[bot] if mention else [])
    message.guild = SimpleNamespace(id=message_guild_id) if message_guild_id else None
    return message


@pytest.mark.asyncio
async def test_a_channel_on_no_old_list_answers_when_tagged_and_ignores_untagged_messages(adapter, monkeypatch):
    monkeypatch.setenv("DISCORD_AUTO_THREAD", "false")
    adapter._discord_history_backfill = lambda: False

    await adapter._handle_message(_general(mention=False))
    adapter.handle_message.assert_not_awaited()

    await adapter._handle_message(_general(mention=True))
    adapter.handle_message.assert_awaited_once()


@pytest.mark.asyncio
async def test_a_channel_that_is_not_enabled_ignores_even_a_tagged_message(adapter, monkeypatch):
    monkeypatch.setenv("DISCORD_AUTO_THREAD", "false")
    adapter._discord_history_backfill = lambda: False
    configure("discord", "300", enabled=False)

    await adapter._handle_message(_general(mention=True))

    adapter.handle_message.assert_not_awaited()


@pytest.mark.asyncio
async def test_free_mode_answers_every_message_in_the_channel_only(adapter, monkeypatch):
    monkeypatch.setenv("DISCORD_AUTO_THREAD", "false")
    configure("discord", "300", mode="free")

    await adapter._handle_message(_general(mention=False))
    adapter.handle_message.assert_awaited_once()

    adapter.handle_message.reset_mock()
    await adapter._handle_message(_general(mention=False, channel_id=301))
    adapter.handle_message.assert_not_awaited()


@pytest.mark.asyncio
async def test_a_setting_for_one_server_does_not_apply_in_another(adapter, monkeypatch):
    monkeypatch.setenv("DISCORD_AUTO_THREAD", "false")
    configure("discord", "300", space_id="77", mode="free")

    await adapter._handle_message(_general(message_guild_id=88))
    adapter.handle_message.assert_not_awaited()

    await adapter._handle_message(_general(message_guild_id=77))
    adapter.handle_message.assert_awaited_once()


@pytest.mark.asyncio
async def test_a_change_in_the_store_applies_to_the_next_message_without_a_restart(adapter, monkeypatch):
    monkeypatch.setenv("DISCORD_AUTO_THREAD", "false")
    adapter._discord_history_backfill = lambda: False
    await adapter._handle_message(_general())
    adapter.handle_message.assert_not_awaited()

    configure("discord", "300", mode="free")
    await adapter._handle_message(_general())
    adapter.handle_message.assert_awaited_once()

    adapter.handle_message.reset_mock()
    configure("discord", "300", enabled=False)
    await adapter._handle_message(_general(mention=True))
    adapter.handle_message.assert_not_awaited()


@pytest.mark.asyncio
async def test_direct_messages_are_untouched_by_channel_settings(adapter):
    configure("discord", enabled=False)
    message = make_message(channel=FakeDMChannel(channel_id=5), content="hi")

    await adapter._handle_message(message)

    adapter.handle_message.assert_awaited_once()


@pytest.mark.asyncio
async def test_instructions_and_skills_reach_the_event(adapter, monkeypatch):
    monkeypatch.setenv("DISCORD_AUTO_THREAD", "false")
    configure("discord", "300", mode="free", instructions="Be brief.", skills=["triage"])

    await adapter._handle_message(_general())

    event = adapter.handle_message.await_args.args[0]
    assert event.channel_prompt == "Be brief."
    assert event.auto_skill == ["triage"]
