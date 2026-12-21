from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from gateway.audience import DEFAULT_MEMBER_TURNS_PER_HOUR, Audience, AudiencePolicy, SenderFacts
from gateway.chat_discord.runtime import DiscordBots
from gateway.chat_discord.thread_scope import (
    ThreadAudience,
    ThreadOutputs,
    ThreadScope,
    ThreadScopes,
    thread_audience_policy,
)
from gateway.config import GatewayConfig, Platform
from gateway.session import SessionSource

GUILD = "500"
PARENT = "100"
LISTED = "101"
SIBLING = "102"
EVERYONE = "103"
OTHER = "200"


def entry(**overrides):
    return {"parent_id": PARENT, "guild_id": GUILD, "name": "release-chat", **overrides}


def test_missing_keys_take_the_documented_defaults():
    scope = ThreadScopes.parse({LISTED: {"parent_id": PARENT, "guild_id": GUILD}}).thread(LISTED)
    assert scope == ThreadScope(
        thread_id=LISTED, parent_id=PARENT, guild_id=GUILD, name="", replies=True, require_mention=True,
        audience=ThreadAudience.ALLOWED,
        outputs=ThreadOutputs(tool_progress=False, interim=False, status=False, warnings=True))


def test_every_key_is_parsed_and_a_listed_thread_fences_its_parent_only():
    scopes = ThreadScopes.parse({LISTED: entry(
        replies=False, require_mention=False, audience="everyone",
        outputs={"tool_progress": True, "interim": True, "status": True, "warnings": False})})
    scope = scopes.thread(LISTED)
    assert (scope.name, scope.replies, scope.require_mention, scope.audience) == (
        "release-chat", False, False, ThreadAudience.EVERYONE)
    assert scope.outputs == ThreadOutputs(tool_progress=True, interim=True, status=True, warnings=False)
    assert scopes.fences(PARENT) and not scopes.fences(OTHER) and not scopes.fences(LISTED)
    assert scopes.thread(SIBLING) is None


@pytest.mark.parametrize("raw", [
    None, "threads", [], 7,
    {"abc": entry()},
    {"": entry()},
    {True: entry()},
    {LISTED: "not-a-mapping"},
    {LISTED: {"guild_id": GUILD}},
    {LISTED: entry(parent_id="general")},
    {LISTED: entry(parent_id=None)},
    {LISTED: entry(guild_id="guild")},
    {LISTED: entry(audience="strangers")},
    {LISTED: entry(audience=3)},
    {LISTED: entry(replies="maybe")},
    {LISTED: entry(require_mention=[])},
    {LISTED: entry(outputs="all")},
    {LISTED: entry(outputs={"warnings": "loud"})},
    {LISTED: entry(name=12)},
])
def test_malformed_entries_are_skipped_without_raising(raw):
    scopes = ThreadScopes.parse(raw)
    assert scopes.thread(LISTED) is None
    assert not scopes.fences(PARENT)


def test_one_malformed_entry_does_not_drop_its_valid_neighbours():
    scopes = ThreadScopes.parse({LISTED: entry(), SIBLING: entry(audience="nobody"), 104: entry()})
    assert scopes.thread(LISTED) is not None and scopes.thread("104") is not None
    assert scopes.thread(SIBLING) is None


def test_serializer_round_trips_through_the_parser():
    scope = ThreadScopes.parse({LISTED: entry(replies=False, audience="owner", outputs={"status": True})}).thread(LISTED)
    written = scope.to_config()
    assert written == {
        "parent_id": PARENT, "guild_id": GUILD, "name": "release-chat", "parent_name": "", "replies": False,
        "require_mention": True, "audience": "owner",
        "outputs": {"tool_progress": False, "interim": False, "status": True, "warnings": True}}
    assert ThreadScopes.parse({LISTED: written}).thread(LISTED) == scope
    scopes = ThreadScopes.parse({LISTED: written, EVERYONE: entry()})
    assert ThreadScopes.parse(scopes.to_config()) == scopes


@pytest.mark.parametrize("channel, parent, fenced, active", [
    (OTHER, None, False, False),
    (PARENT, None, True, False),
    (SIBLING, PARENT, True, False),
    (LISTED, PARENT, False, True),
    ("104", PARENT, True, False),
    ("105", OTHER, False, False),
])
def test_place_of_a_channel_or_thread(channel, parent, fenced, active):
    scopes = ThreadScopes.parse({LISTED: entry(), "104": entry(replies=False)})
    place = scopes.place(channel, parent)
    assert (place.fenced, place.active) == (fenced, active)


def test_discord_bots_hands_the_parsed_scopes_to_the_adapter():
    scopes = DiscordBots().thread_scopes({LISTED: entry()})
    assert scopes.place(SIBLING, PARENT).fenced


def config_with(threads):
    return {"discord": {"threads": threads}}


def test_an_everyone_thread_admits_members_there_only_at_the_default_rate():
    base = AudiencePolicy.owner_only()
    config = config_with({EVERYONE: entry(audience="everyone"), LISTED: entry(), "104": entry(
        audience="everyone", replies=False)})
    member = SenderFacts(user_id="66", scope_id=GUILD, same_scope=True, is_bot=False, is_restricted=False,
                         display_name="Stranger")
    opened = thread_audience_policy(config, EVERYONE, base)
    assert opened.admits(member) and opened.member_turns_per_hour == DEFAULT_MEMBER_TURNS_PER_HOUR
    for chat_id in (LISTED, "104", SIBLING, PARENT, OTHER, None):
        assert not thread_audience_policy(config, chat_id, base).admits(member)
    bot = SenderFacts(user_id="77", scope_id=GUILD, same_scope=True, is_bot=True, is_restricted=False,
                      display_name="Bot")
    assert not opened.admits(bot)


def runner():
    from gateway.run import GatewayRunner
    instance = object.__new__(GatewayRunner)
    instance.config = GatewayConfig()
    return instance


def discord_member(chat_id: str) -> SessionSource:
    source = SessionSource(platform=Platform.DISCORD, chat_id=chat_id, chat_type="thread", user_id="66",
                           user_name="Stranger", thread_id=chat_id, guild_id=GUILD, audience=Audience.MEMBER)
    source._sender_facts = SenderFacts(user_id="66", scope_id=GUILD, same_scope=True, is_bot=False,
                                       is_restricted=False, display_name="Stranger")
    return source


def test_runner_member_gates_admit_a_member_only_in_its_everyone_thread(monkeypatch):
    threads = {EVERYONE: entry(audience="everyone"), LISTED: entry()}
    monkeypatch.setattr("hermes_cli.config.read_raw_config_readonly", lambda: config_with(threads))
    instance = runner()
    event = SimpleNamespace(get_command=lambda: None, message_type="text", text="hi")
    inside, elsewhere = discord_member(EVERYONE), discord_member(LISTED)
    assert instance._member_policy_admits(inside) and instance._member_resume_authorized(inside)
    assert asyncio.run(instance._admit_member_event(event, inside))
    assert not instance._member_policy_admits(elsewhere) and not instance._member_resume_authorized(elsewhere)
    assert not asyncio.run(instance._admit_member_event(event, elsewhere))
    threads[EVERYONE] = entry(audience="allowed")
    assert not instance._member_policy_admits(inside)
