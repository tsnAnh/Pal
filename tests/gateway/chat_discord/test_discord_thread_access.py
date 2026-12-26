from __future__ import annotations

from pathlib import Path

import pytest

from gateway.chat_discord.default_profile import default_profile_scope
from hermes_cli.config import load_config, read_raw_config, save_config
from tests.gateway.chat_discord.discord_kit import Kit
from tests.gateway.chat_discord.test_discord_access import CHANNEL, FRIEND, ROLE, Server, env_file, reason
from tui_gateway.ws_legacy_fallback import _connection_profile_home

THREAD_GUILD = "600000000000000001"
PARENT = "610000000000000001"
OTHER_PARENT = "610000000000000002"
ALPHA = "620000000000000001"
BETA = "620000000000000002"
GAMMA = "620000000000000003"
UNLISTED = "620000000000000009"


def stored_threads() -> dict:
    with default_profile_scope():
        discord = read_raw_config().get("discord") or {}
    return discord.get("threads") or {}


def seed_threads() -> None:
    with default_profile_scope():
        config = load_config()
        config.setdefault("discord", {})["threads"] = {
            BETA: {"parent_id": PARENT, "guild_id": THREAD_GUILD, "name": "beta", "parent_name": "releases"},
            GAMMA: {"parent_id": OTHER_PARENT, "guild_id": THREAD_GUILD, "name": "gamma", "parent_name": "lobby",
                    "audience": "everyone"},
            ALPHA: {"parent_id": PARENT, "guild_id": THREAD_GUILD, "name": "alpha", "parent_name": "releases",
                    "require_mention": False, "outputs": {"tool_progress": True}},
        }
        save_config(config)


def wire(thread_id: str, **changes) -> dict:
    return {"thread_id": thread_id, "parent_id": "1", "guild_id": "2", "name": "renamed", "parent_name": "renamed",
            "replies": True, "require_mention": True, "audience": "allowed",
            "outputs": {"tool_progress": False, "interim": False, "status": False, "warnings": True}, **changes}


@pytest.fixture
def api(tmp_path, monkeypatch):
    kit = Kit(tmp_path, monkeypatch)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    server = Server(kit, monkeypatch)
    seed_threads()
    return server


def test_get_lists_every_thread_by_guild_then_parent_then_name(api):
    threads = api.get()["threads"]
    assert [t["thread_id"] for t in threads] == [ALPHA, BETA, GAMMA]
    assert threads[0] == {
        "thread_id": ALPHA, "parent_id": PARENT, "guild_id": THREAD_GUILD, "name": "alpha", "parent_name": "releases",
        "replies": True, "require_mention": False, "audience": "allowed",
        "outputs": {"tool_progress": True, "interim": False, "status": False, "warnings": True}}


def test_set_replaces_the_list_and_keeps_stored_names_and_places(api):
    reloads = api.kit.runtime.reloads
    edited = wire(ALPHA, replies=False, require_mention=True, audience="owner",
                  outputs={"tool_progress": False, "interim": True, "status": True, "warnings": False})
    done = api.set(threads=[edited, wire(GAMMA)], expected_revision=0)["result"]
    assert done["revision"] == 1
    assert done["threads"] == [
        {"thread_id": ALPHA, "parent_id": PARENT, "guild_id": THREAD_GUILD, "name": "alpha", "parent_name": "releases",
         "replies": False, "require_mention": True, "audience": "owner",
         "outputs": {"tool_progress": False, "interim": False, "status": True, "warnings": False}},
        {"thread_id": GAMMA, "parent_id": OTHER_PARENT, "guild_id": THREAD_GUILD, "name": "gamma",
         "parent_name": "lobby", "replies": True, "require_mention": True, "audience": "allowed",
         "outputs": {"tool_progress": False, "interim": False, "status": False, "warnings": True}}]
    assert set(stored_threads()) == {ALPHA, GAMMA}
    assert api.kit.runtime.reloads == reloads and api.kit.restarts == []
    assert api.get() == done


def test_a_threads_only_set_leaves_people_roles_channels_and_mention_alone(api):
    before = api.set(members=[FRIEND], role_ids=[ROLE], channel_ids=[CHANNEL], require_mention=False,
                     expected_revision=0)["result"]
    reloads, users = api.kit.runtime.reloads, env_file("DISCORD_ALLOWED_USERS")
    done = api.set(threads=[wire(BETA, replies=False)], expected_revision=1)["result"]
    assert done["revision"] == 2 and [t["thread_id"] for t in done["threads"]] == [BETA]
    keys = ("policy", "members", "role_ids", "channel_ids", "require_mention")
    assert {key: done[key] for key in keys} == {key: before[key] for key in keys}
    assert api.kit.runtime.reloads == reloads and env_file("DISCORD_ALLOWED_USERS") == users


def test_an_unlisted_thread_cannot_be_added_from_the_app(api):
    before = api.get()
    assert reason(api.set(threads=[wire(ALPHA), wire(UNLISTED)], expected_revision=0)) == "invalid_input"
    assert api.get() == before and set(stored_threads()) == {ALPHA, BETA, GAMMA}


@pytest.mark.parametrize("threads", [
    [wire("thread-one")], [wire(ALPHA, parent_id="general")], [wire(ALPHA, audience="nobody")],
    [wire(ALPHA), wire(ALPHA)], [wire(ALPHA, outputs={"tool_progress": True})],
])
def test_a_malformed_thread_entry_is_refused(api, threads):
    assert reason(api.set(threads=threads, expected_revision=0)) == "invalid_input"
    assert api.get()["revision"] == 0


def test_a_stale_revision_is_refused_and_keeps_the_threads(api):
    api.set(threads=[wire(ALPHA)], expected_revision=0)
    assert reason(api.set(threads=[wire(ALPHA, replies=False)], expected_revision=0)) == "stale_revision"
    assert stored_threads()[ALPHA]["replies"] is True


def test_resetting_to_owner_only_keeps_the_listed_threads(api):
    api.set(members=[FRIEND], expected_revision=0)
    done = api.set(policy="owner_only", expected_revision=1)["result"]
    assert done["policy"] == "owner_only" and [t["thread_id"] for t in done["threads"]] == [ALPHA, BETA, GAMMA]


def test_leaving_threads_out_keeps_them(api):
    done = api.set(role_ids=[ROLE], expected_revision=0)["result"]
    assert [t["thread_id"] for t in done["threads"]] == [ALPHA, BETA, GAMMA]


def test_a_failed_revision_bump_puts_the_threads_back(api, monkeypatch):
    before = stored_threads()

    def broken(*_args):
        raise OSError("disk full")
    monkeypatch.setattr("gateway.chat_discord.access.bump_revision", broken)
    assert reason(api.set(threads=[wire(ALPHA, replies=False)], expected_revision=0)) == "apply_failed"
    assert stored_threads() == before


def test_another_profiles_connection_cannot_change_threads(api):
    token = _connection_profile_home.set("/some/profiles/bee")
    try:
        error = api.set(threads=[wire(ALPHA, replies=False)], expected_revision=0)["error"]
    finally:
        _connection_profile_home.reset(token)
    assert error["data"]["reason"] == "owner_only" and stored_threads()[ALPHA].get("replies", True) is True
