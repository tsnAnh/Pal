from __future__ import annotations

import pytest

from gateway.channel_settings.resolver import store_for
from gateway.channel_settings.types import Channel, Defaults
from hermes_cli.profiles import create_profile, get_profile_dir
from tests.gateway.chat_discord.discord_kit import BOT, Kit
from tests.gateway.chat_discord.fake_discord import GUILD_ID, OWNER_ID
from tui_gateway import chat_providers, server
from tui_gateway.ws_legacy_fallback import _connection_profile_home

DEFAULTS = {"level": "defaults", "platform": "discord"}
CHANNEL = {"level": "channel", "platform": "discord", "space_id": GUILD_ID, "channel_id": "321"}


class Rpc:
    def __init__(self, kit: Kit):
        self.kit = kit

    def call(self, method: str, **params) -> dict:
        return server.handle_request({"id": "1", "method": method, "params": {"profile": BOT, **params}})

    def ok(self, method: str, **params) -> dict:
        response = self.call(method, **params)
        assert "error" not in response, response["error"]
        return response["result"]

    def reason(self, method: str, **params) -> str:
        return self.call(method, **params)["error"]["data"]["reason"]

    @property
    def store(self):
        return store_for(get_profile_dir(BOT))


@pytest.fixture
def rpc(tmp_path, monkeypatch):
    kit = Kit(tmp_path, monkeypatch)
    monkeypatch.setattr(server, "_hermes_home", kit.home)
    monkeypatch.setattr("gateway.chat_install_runtime.build_service", lambda _home: kit.service())
    monkeypatch.setattr(chat_providers, "PROVIDER_FACTORIES", {"discord": lambda **_: kit.provider})
    create_profile(BOT, no_alias=True, no_skills=True)
    kit.service().store.save_installation(kit.install(), [], OWNER_ID)
    return Rpc(kit)


def test_get_shows_the_effective_view_and_where_each_value_comes_from(rpc):
    body = rpc.ok("chat.channels.get", **CHANNEL)

    assert body["scope"] == CHANNEL and body["revision"] == 0
    assert body["effective"]["values"]["mode"] == "mention" and body["effective"]["values"]["enabled"] is False
    assert body["effective"]["sources"]["mode"] == {"level": "builtin"}
    assert body["settings"]["mode"] is None


def test_set_changes_only_the_listed_fields_and_shows_the_inherited_source(rpc):
    rpc.ok("chat.channels.set", **DEFAULTS, changes={"mode": "free"}, expected_revision=0)

    body = rpc.ok("chat.channels.set", **CHANNEL, changes={"instructions": "Be brief."}, expected_revision=1)

    assert body["settings"]["instructions"] == "Be brief." and body["settings"]["mode"] is None
    assert body["effective"]["values"]["mode"] == "free"
    assert body["effective"]["sources"]["mode"] == DEFAULTS
    assert body["effective"]["sources"]["instructions"] == CHANNEL and body["revision"] == 2


def test_a_null_change_puts_the_field_back_to_inherit(rpc):
    rpc.ok("chat.channels.set", **CHANNEL, changes={"mode": "free"})

    body = rpc.ok("chat.channels.set", **CHANNEL, changes={"mode": None})

    assert body["settings"]["mode"] is None and body["effective"]["values"]["mode"] == "mention"


def test_a_stale_revision_writes_nothing(rpc):
    rpc.ok("chat.channels.set", **CHANNEL, changes={"mode": "free"}, expected_revision=0)

    assert rpc.reason("chat.channels.set", **CHANNEL, changes={"enabled": False}, expected_revision=0) == "stale_revision"
    assert rpc.reason("chat.channels.delete", **CHANNEL, expected_revision=0) == "stale_revision"

    assert rpc.store.get(Channel("discord", GUILD_ID, "321")).enabled is None
    assert rpc.store.get(Channel("discord", GUILD_ID, "321")).mode.value == "free"


@pytest.mark.parametrize("changes", [
    {"mode": "loud"}, {"enabled": "yes"}, {"skills": "triage"}, {"colour": "red"}, {"model": 3},
    {"enabled": False, "mode": "loud"},
])
def test_an_invalid_value_is_refused_and_nothing_is_written(rpc, changes):
    before = rpc.store.revision

    assert rpc.reason("chat.channels.set", **CHANNEL, changes=changes) == "invalid_input"

    assert rpc.store.revision == before and rpc.store.get(Channel("discord", GUILD_ID, "321")).is_empty()


@pytest.mark.parametrize("scope", [
    {"level": "channel", "platform": "discord", "space_id": GUILD_ID},
    {"level": "space", "platform": "discord", "space_id": GUILD_ID, "channel_id": "321"},
    {"level": "defaults", "platform": "discord", "space_id": GUILD_ID},
    {"level": "defaults", "platform": "teams"},
])
def test_a_scope_that_does_not_fit_its_level_is_refused(rpc, scope):
    assert rpc.reason("chat.channels.get", **scope) == "invalid_input"


def test_delete_returns_every_field_of_the_level_to_inherit(rpc):
    rpc.ok("chat.channels.set", **CHANNEL, changes={"mode": "free", "skills": ["triage"]})

    body = rpc.ok("chat.channels.delete", **CHANNEL)

    assert body["settings"] == {"enabled": None, "instructions": None, "model": None, "skills": None,
                                "mode": None, "audience": None}
    assert body["effective"]["values"]["mode"] == "mention"


def test_spaces_lists_every_channel_of_the_installed_server_including_those_not_enabled(rpc):
    general = rpc.kit.fake.add_channel("general")
    rpc.kit.fake.add_channel("voice-room", kind=2)
    rpc.ok("chat.channels.set", **DEFAULTS, changes={"enabled": False})
    rpc.ok("chat.channels.set", **{**CHANNEL, "channel_id": general}, changes={"enabled": True, "mode": "free"})

    body = rpc.ok("chat.channels.spaces")

    [space] = body["spaces"]
    assert (space["platform"], space["space_id"]) == ("discord", GUILD_ID)
    rows = {row["name"]: row for row in space["channels"]}
    assert set(rows) == {"general", "pal-helper"}
    assert rows["general"] == {"id": general, "name": "general", "kind": "text", "enabled": True, "mode": "free"}
    assert rows["pal-helper"]["enabled"] is False and rows["pal-helper"]["mode"] == "mention"
    assert body["revision"] == rpc.store.revision


def test_spaces_fails_unavailable_when_a_channel_list_cannot_load(rpc, monkeypatch):
    def broken(_installation):
        raise RuntimeError("discord said token xoxb-secret")

    monkeypatch.setattr(rpc.kit.provider, "list_spaces", broken)

    response = rpc.call("chat.channels.spaces")

    assert response["error"]["data"]["reason"] == "unavailable"
    assert "xoxb-secret" not in str(response)


def test_only_the_owner_connection_may_read_or_change_channel_settings(rpc):
    token = _connection_profile_home.set("/some/profiles/bee")
    try:
        for method, params in [("chat.channels.spaces", {}), ("chat.channels.get", CHANNEL),
                               ("chat.channels.set", {**CHANNEL, "changes": {"enabled": False}}),
                               ("chat.channels.delete", CHANNEL)]:
            error = rpc.call(method, **params)["error"]
            assert error["code"] == 4403 and error["data"]["reason"] == "owner_only"
    finally:
        _connection_profile_home.reset(token)
    assert rpc.store.records() == {}


def test_settings_are_kept_per_profile(rpc):
    create_profile("other", no_alias=True, no_skills=True)
    rpc.ok("chat.channels.set", **DEFAULTS, changes={"mode": "free"})

    assert rpc.ok("chat.channels.get", profile="other", **DEFAULTS)["settings"]["mode"] is None
    assert store_for(get_profile_dir("other")).get(Defaults("discord")).is_empty()
