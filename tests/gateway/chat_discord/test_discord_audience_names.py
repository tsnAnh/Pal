from __future__ import annotations

from pathlib import Path

import pytest

from tests.gateway.chat_discord.discord_kit import Kit
from tests.gateway.chat_discord.fake_discord import BOT_ROLE_ID, GUILD_ID
from tests.gateway.chat_discord.test_discord_access import Server, reason

OTHER_GUILD = "100000000000000009"
DELETED_ROLE = "999999999999999999"


@pytest.fixture
def api(tmp_path, monkeypatch):
    kit = Kit(tmp_path, monkeypatch)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    return Server(kit, monkeypatch), kit.fake


def names(api: Server) -> dict:
    response = api.rpc("chat.audience.names")
    assert "error" not in response, response["error"]
    return response["result"]


def test_roles_and_channels_come_back_as_id_to_name(api):
    server, fake = api
    announcements = fake.add_channel("announcements")
    got = names(server)
    assert got["roles"] == {GUILD_ID: "@everyone", BOT_ROLE_ID: "Pal"}
    assert got["channels"][announcements] == "announcements"
    assert DELETED_ROLE not in got["roles"]


def test_a_server_the_bot_cannot_read_leaves_its_ids_out_and_the_rest_resolve(api):
    server, fake = api
    fake.guild_ids.append(OTHER_GUILD)
    fake.forbidden_guilds.add(OTHER_GUILD)
    got = names(server)
    assert got["roles"][BOT_ROLE_ID] == "Pal" and OTHER_GUILD not in got["roles"]


def test_a_bot_that_is_in_no_readable_server_answers_with_nothing_to_show(api):
    server, fake = api
    fake.hidden_guilds.add(GUILD_ID)
    assert names(server) == {"roles": {}, "channels": {}}


@pytest.mark.parametrize("failure", ["server_error", "network_down", "reject_auth"])
def test_a_discord_failure_answers_provider_failed_and_leaks_no_provider_text(api, failure):
    server, fake = api
    setattr(fake, failure, True)
    response = server.rpc("chat.audience.names")
    assert reason(response) == "provider_failed"
    assert "FAKE-DISCORD-TOKEN" not in str(response)


def test_asking_for_names_changes_nothing_about_the_audience(api):
    server, _ = api
    before = server.get()
    names(server)
    assert server.get() == before
