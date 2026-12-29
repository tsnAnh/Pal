from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

import plugins.platforms.discord.adapter as discord_platform
from gateway.chat_audience import bump_revision, read_revision
from gateway.config import Platform, load_gateway_config
from hermes_cli.config import read_raw_config
from plugins.platforms.discord.adapter import DiscordAdapter
from plugins.platforms.discord.adapter_scope_command import PalScopeCommand
from tests.gateway.channel_settings.helpers import enable_only
from tests.gateway.test_discord_thread_scope import (
    ALLOWED, GUILD, LISTED, OTHER, OWNER, PARENT, PAUSED, SIBLING, FakeDM, FakeThread, message, other, parent,
    thread_config, wire, write_config,
)
from tui_gateway.chat_install import StaleRevision

LATE = 105


class FakeTree:
    def __init__(self):
        self.commands = {}

    def get_command(self, name):
        return self.commands.get(name)

    def add_command(self, command):
        self.commands[command.name] = command


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    for var in ("DISCORD_ALLOWED_USERS", "HERMES_BRIDGED_DISCORD_ALLOWED_USERS"):
        monkeypatch.setenv(var, "")
        monkeypatch.delenv(var)
    for var in ("DISCORD_AUTO_THREAD", "DISCORD_IGNORED_CHANNELS", "DISCORD_ALLOW_ALL_USERS", "GATEWAY_ALLOW_ALL_USERS"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(discord_platform.discord, "DMChannel", FakeDM, raising=False)
    monkeypatch.setattr(discord_platform.discord, "Thread", FakeThread, raising=False)
    return tmp_path


def connect(home, threads):
    write_config(home, threads)
    adapter = wire(DiscordAdapter(load_gateway_config().platforms[Platform.DISCORD]))
    adapter._mark_live_gate_baseline()
    adapter._notify_unauthorized_slash = AsyncMock()
    return adapter, PalScopeCommand(adapter)


@pytest.fixture
def fenced(home):
    return connect(home, thread_config())


def interaction(channel, *, user=OWNER, guild=True):
    return SimpleNamespace(
        channel=channel, channel_id=channel.id, guild=SimpleNamespace(id=GUILD) if guild else None,
        guild_id=GUILD if guild else None, user=SimpleNamespace(id=user, roles=[]),
        command=SimpleNamespace(qualified_name="pal-scope add", name="add"),
        response=SimpleNamespace(send_message=AsyncMock()))


def reply(call) -> str:
    call.response.send_message.assert_awaited_once()
    assert call.response.send_message.await_args.kwargs.get("ephemeral") is True
    return call.response.send_message.await_args.args[0]


def threads() -> dict:
    return (read_raw_config().get("discord") or {}).get("threads") or {}


def test_registers_one_owner_command_group_next_to_pal(fenced, monkeypatch):
    adapter, _ = fenced
    monkeypatch.setattr(discord_platform.discord.app_commands, "autocomplete", lambda **_: (lambda fn: fn),
                        raising=False)
    tree = FakeTree()
    adapter._register_pal_command(tree)
    group = tree.commands["pal-scope"]
    assert sorted(group._children) == ["add", "remove", "set", "show"]
    assert "pal" in tree.commands


@pytest.mark.asyncio
async def test_a_non_owner_is_refused_and_nothing_changes(fenced):
    _, command = fenced
    call = interaction(FakeThread(LISTED, parent), user=ALLOWED)
    await command.add(call)
    assert reply(call) == "Only the owner can use /pal-scope."
    assert read_revision("discord") == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("place", ["channel", "dm"])
async def test_it_only_works_inside_a_server_thread(home, place):
    _, command = connect(home, {})
    call = interaction(other, guild=False) if place == "dm" else interaction(other)
    await command.add(call)
    assert reply(call) == "Use /pal-scope inside a thread in a server."
    assert threads() == {}


@pytest.mark.asyncio
async def test_add_fences_the_parent_so_the_next_sibling_message_is_dropped(home):
    adapter, command = connect(home, {})
    sibling = FakeThread(SIBLING, parent)
    assert await adapter._dispatch_discord_message(message(sibling)) is True
    adapter.handle_message.reset_mock()
    call = interaction(FakeThread(LISTED, parent))
    await command.add(call)
    assert reply(call) == ("Pal now only talks in this thread inside #releases. "
                           "Other threads there and the channel itself are ignored.\nPal answers here.")
    stored = threads()[str(LISTED)]
    assert (stored["parent_id"], stored["guild_id"], stored["name"], stored["parent_name"]) == (
        str(PARENT), str(GUILD), f"thread-{LISTED}", "releases")
    assert await adapter._dispatch_discord_message(message(sibling)) is False
    assert await adapter._dispatch_discord_message(message(FakeThread(LISTED, parent))) is True
    assert read_revision("discord") == 1
    with pytest.raises(StaleRevision):
        bump_revision("discord", 0)


@pytest.mark.asyncio
async def test_add_twice_says_it_is_already_listed(fenced):
    _, command = fenced
    call = interaction(FakeThread(LISTED, parent))
    await command.add(call)
    assert "already" in reply(call)
    assert read_revision("discord") == 0


@pytest.mark.asyncio
async def test_add_works_from_an_unlisted_thread_under_a_fenced_parent_even_when_the_channel_is_not_enabled(fenced):
    adapter, command = fenced
    enable_only("discord", str(OTHER))
    call = interaction(FakeThread(LATE, parent))
    call.command.qualified_name = "pal-scope add"
    assert adapter._evaluate_slash_authorization(call) == (True, None)
    await command.add(call)
    assert reply(call) == "Pal now talks in this thread too. In #releases it only talks in the 3 listed threads.\nPal answers here."
    assert str(LATE) in threads()
    stranger = interaction(FakeThread(SIBLING, parent), user=ALLOWED)
    assert adapter._evaluate_slash_authorization(stranger)[0] is False
    status = interaction(FakeThread(SIBLING, parent))
    status.command = SimpleNamespace(qualified_name="status", name="status")
    assert adapter._evaluate_slash_authorization(status)[0] is False


@pytest.mark.asyncio
async def test_set_works_in_a_paused_thread_and_reports_the_new_settings(fenced):
    _, command = fenced
    call = interaction(FakeThread(PAUSED, parent))
    await command.update(call, replies=True, mention=False, who="everyone", tool_progress=True, warnings=False)
    text = reply(call)
    assert "Replies: on" in text and "Needs a mention: no" in text and "Who can talk: everyone" in text
    stored = threads()[str(PAUSED)]
    assert (stored["replies"], stored["require_mention"], stored["audience"]) == (True, False, "everyone")
    assert stored["outputs"]["tool_progress"] is True and stored["outputs"]["warnings"] is False
    assert "interim" not in stored["outputs"] and "Progress messages" not in text
    assert read_revision("discord") == 1


@pytest.mark.asyncio
async def test_set_on_an_unlisted_thread_asks_to_add_it_first(fenced):
    _, command = fenced
    call = interaction(FakeThread(SIBLING, parent))
    await command.update(call, replies=False)
    assert "/pal-scope add" in reply(call)
    assert str(SIBLING) not in threads()


@pytest.mark.asyncio
async def test_show_reports_the_thread_and_the_count_in_its_channel(fenced):
    _, command = fenced
    listed = interaction(FakeThread(LISTED, parent))
    await command.show(listed)
    assert "Replies: on" in reply(listed) and "2 listed threads in #releases" in reply(listed)
    unlisted = interaction(FakeThread(SIBLING, parent))
    await command.show(unlisted)
    assert "isn't listed" in reply(unlisted) and "2 listed threads in #releases" in reply(unlisted)


@pytest.mark.asyncio
async def test_removing_the_last_thread_under_a_channel_unfences_it(fenced):
    adapter, command = fenced
    sibling = FakeThread(SIBLING, parent)
    first = interaction(FakeThread(LISTED, parent))
    await command.remove(first)
    assert "no longer limited" not in reply(first)
    assert await adapter._dispatch_discord_message(message(sibling)) is False
    last = interaction(FakeThread(PAUSED, parent))
    await command.remove(last)
    assert "#releases is no longer limited" in reply(last)
    assert set(threads()) == {"104"} and read_revision("discord") == 2
    assert await adapter._dispatch_discord_message(message(sibling)) is True


@pytest.mark.asyncio
async def test_a_store_failure_is_reported_plainly(fenced, monkeypatch):
    adapter, command = fenced

    def broken(*_args, **_kwargs):
        raise OSError("/secret/path/config.yaml")
    monkeypatch.setattr(adapter._bots().listed_threads, "add", broken)
    call = interaction(FakeThread(SIBLING, parent))
    await command.add(call)
    assert reply(call) == "I couldn't save that. Try again in a moment."
