from __future__ import annotations

import pytest
import pytest_asyncio
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway.channel_settings.resolver import resolve, store_for
from gateway.channel_settings.service import LiveChannel, LiveSpace
from gateway.channel_settings.types import Channel, Mode
from gateway.config import PlatformConfig
from gateway.platforms import api_server_channels
from gateway.platforms.api_server import APIServerAdapter
from hermes_cli.profiles import get_profile_dir

KEY = "owner-key"
AUTH = {"Authorization": f"Bearer {KEY}"}
GENERAL = "?platform=discord&space=77&channel=300"


@pytest_asyncio.fixture
async def client():
    adapter = APIServerAdapter(PlatformConfig(enabled=True, extra={"key": KEY}))
    app = web.Application()
    for method, path, handler in adapter._http_route_table():
        if path.startswith(("/v1/channels", "/v1/spaces")):
            app.router.add_route(method, path, handler)
    async with TestClient(TestServer(app)) as test_client:
        yield test_client


def home():
    return get_profile_dir("default")


@pytest.mark.asyncio
@pytest.mark.parametrize("method, path", [
    ("GET", "/v1/channels?platform=discord"), ("POST", "/v1/channels"),
    ("DELETE", "/v1/channels?platform=discord"), ("GET", "/v1/spaces"),
])
async def test_every_route_needs_the_owner_key(client, method, path):
    assert (await client.request(method, path)).status == 401
    assert (await client.request(method, path, headers={"Authorization": "Bearer wrong"})).status == 401


@pytest.mark.asyncio
async def test_get_reads_own_settings_and_shows_the_effective_view_with_sources_only_on_request(client):
    store_for(home()).update(Channel("discord", "77", "300"), {"instructions": "Be brief."})

    plain = await client.get(f"/v1/channels{GENERAL}", headers=AUTH)
    full = await client.get(f"/v1/channels{GENERAL}&effective=1", headers=AUTH)

    assert plain.status == 200
    body = await plain.json()
    assert "effective" not in body and body["settings"]["instructions"] == "Be brief."
    effective = (await full.json())["effective"]
    assert effective["values"]["mode"] == "mention"
    assert effective["sources"]["mode"] == {"level": "builtin"}
    assert effective["sources"]["instructions"]["channel_id"] == "300"


@pytest.mark.asyncio
async def test_a_post_applies_to_the_next_message_with_no_restart_and_a_delete_returns_to_inherit(client):
    assert resolve("discord", "77", "300", home=home()).values.mode is Mode.MENTION

    posted = await client.post(
        f"/v1/channels{GENERAL}", headers=AUTH, json={"changes": {"mode": "free"}, "expected_revision": 0})

    assert posted.status == 200 and (await posted.json())["revision"] == 1
    assert resolve("discord", "77", "300", home=home()).values.mode is Mode.FREE

    deleted = await client.delete(f"/v1/channels{GENERAL}", headers=AUTH)

    assert deleted.status == 200
    assert resolve("discord", "77", "300", home=home()).values.mode is Mode.MENTION


@pytest.mark.asyncio
async def test_a_post_may_carry_the_scope_in_the_body(client):
    posted = await client.post("/v1/channels", headers=AUTH, json={
        "platform": "slack", "space": "T1", "channel": "C1", "changes": {"enabled": False}})

    assert posted.status == 200
    assert resolve("slack", "T1", "C1", home=home()).values.enabled is False


@pytest.mark.asyncio
@pytest.mark.parametrize("body", [
    {"changes": {"mode": "loud"}}, {"changes": {"colour": "red"}}, {"changes": "free"}, {},
    {"changes": {"mode": "free"}, "expected_revision": "abc"},
])
async def test_an_invalid_post_is_a_400_and_writes_nothing(client, body):
    response = await client.post(f"/v1/channels{GENERAL}", headers=AUTH, json=body)

    assert response.status == 400 and (await response.json())["error"]["code"] == "invalid_input"
    assert store_for(home()).revision == 0


@pytest.mark.asyncio
async def test_a_stale_revision_is_a_409_and_writes_nothing(client):
    store_for(home()).update(Channel("discord", "77", "300"), {"mode": "free"})

    response = await client.post(
        f"/v1/channels{GENERAL}", headers=AUTH, json={"changes": {"enabled": False}, "expected_revision": 0})

    assert response.status == 409 and (await response.json())["error"]["code"] == "stale_revision"
    assert store_for(home()).get(Channel("discord", "77", "300")).enabled is None


@pytest.mark.asyncio
@pytest.mark.parametrize("query", ["", "?platform=teams", "?platform=discord&channel=300"])
async def test_a_bad_scope_is_a_400(client, query):
    assert (await client.get(f"/v1/channels{query}", headers=AUTH)).status == 400


@pytest.mark.asyncio
async def test_spaces_lists_the_live_channels_with_what_applies_to_each(client, monkeypatch):
    monkeypatch.setattr(api_server_channels, "_live_spaces", lambda bot: [LiveSpace(
        "discord", "77", "Pal Server", [LiveChannel("300", "general", "text"), LiveChannel("301", "ops", "private")])])
    store_for(home()).update(Channel("discord", "77", "300"), {"mode": "free"})
    store_for(home()).update(Channel("discord", "77", "301"), {"enabled": False})

    response = await client.get("/v1/spaces", headers=AUTH)

    assert response.status == 200
    [space] = (await response.json())["spaces"]
    assert {row["name"]: (row["enabled"], row["mode"]) for row in space["channels"]} == {
        "general": (True, "free"), "ops": (False, "mention")}


@pytest.mark.asyncio
async def test_spaces_fails_503_when_a_list_cannot_load(client, monkeypatch):
    def broken(bot):
        raise RuntimeError("slack said xoxb-secret")

    monkeypatch.setattr(api_server_channels, "_live_spaces", broken)

    response = await client.get("/v1/spaces", headers=AUTH)

    assert response.status == 503
    assert (await response.json())["error"]["code"] == "unavailable" and "xoxb-secret" not in await response.text()
