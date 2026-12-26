from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from gateway import connector_requests
from gateway.connector_requests import Answered, Decision
from gateway.session_authority import LiveSession, SessionAuthority
from gateway.session_connector_access_controls import allow_connected, answer, bots, set_
from gateway.session_contract import SessionActor, SessionRef
from persistence.core.errors import AuthorityRefusal
from tests.fixtures.storage_seed import seed_session
from tests.gateway.fixtures.storage_handles import storage_handle
from tests.tools.connector_access.world import GITHUB, install
from tools.connector_access import BotAccess, Standing, ask, grants, record, requests

pytestmark = pytest.mark.asyncio
CAPABILITIES = ("session:read", "session:respond", "session:control")


@pytest.fixture
def desk(tmp_path, monkeypatch):
    made = install(tmp_path, monkeypatch)
    made.permissions(default=BotAccess(), helper=BotAccess())
    store = storage_handle(made.root)
    seed_session(store, "bot-chat", "local")
    store.sessions.set_title("bot-chat", "Bot Chat")
    authority = SessionAuthority(SimpleNamespace(_draining=False), profile_id=str(made.root), instance_id="desk",
                                 epoch=store.runtime.begin_epoch(instance_id="desk"), persistence=store)
    made.live = authority.sessions["bot-chat"] = LiveSession(None, "bot-chat-route")
    made.actor = SessionActor("owner", str(made.root), frozenset(CAPABILITIES), "phone")
    made.connection = SimpleNamespace(authority=authority, actor=made.actor, host_scoped=True)
    made.ref = SessionRef(str(made.root), "bot-chat")
    made.sent = []

    async def delivered(_authority, params):
        made.sent.append(params["message"])
        return {"status": "queued"}

    monkeypatch.setattr("gateway.clarify_queue.bot_delivery", delivered)
    monkeypatch.setattr("gateway.connector_requests.waiting_on_user", lambda *a, **k: None)
    return made


async def shown_card(desk) -> dict:
    await connector_requests.sweep(desk.connection.authority)
    (card,) = connector_requests.cards(desk.connection.authority, "bot-chat", 1)
    return card


def reply(desk, card, decision):
    return answer(desk.connection, desk.ref, {"session_id": "bot-chat", "prompt_id": card["prompt_id"], "decision": decision})


async def test_an_app_that_is_not_connected_offers_connect_and_the_work_continues_once_it_is(desk):
    await desk.connection.authority.attach(desk.actor, desk.ref)
    assert ask("stripe", "To read the last invoice.", asked_directly=True).standing is Standing.WAITING
    card = await shown_card(desk)
    assert card["connected"] is False and card["purpose"] == "To read the last invoice." and card["capabilities"]

    assert await reply(desk, card, "allow") == {"status": Answered.NOT_CONNECTED}
    assert not grants.bots()["default"].allowed

    await allow_connected(desk.connection, "mcp.servers.set_api_key", {"name": "stripe"}, {"ok": True})
    await connector_requests.sweep(desk.connection.authority)
    assert requests.pending(desk.root), "still waiting for the connection itself"

    desk.servers(desk.root, {"github": GITHUB, "stripe": {"url": "https://mcp.stripe.com", "auth": "oauth"}})
    await asyncio.to_thread(desk.sign_in, "stripe", desk.root)
    await connector_requests.sweep(desk.connection.authority)
    assert not requests.every(desk.root)
    assert len(desk.sent) == 1 and "Answer: allowed" in desk.sent[0]


async def test_connecting_from_one_bots_page_allows_that_bot_only(desk):
    await allow_connected(desk.connection, "mcp.servers.oauth.start", {"name": "linear"}, {"ok": True})
    await allow_connected(desk.connection, "mcp.servers.oauth.start", {"name": "notion"}, {"ok": False})
    await allow_connected(desk.connection, "connectors.connect", {"owner": {"type": "session"}, "connectors": ["gmail"]}, {})
    found = grants.bots()
    assert found["default"].allowed == {"linear"} and not found["helper"].allowed


async def test_only_an_attached_owner_app_can_answer_and_only_the_install_owner_can_change_settings(desk):
    ask("github", "To read issues.", asked_directly=True)
    card = await shown_card(desk)
    with pytest.raises(AuthorityRefusal, match="permission_denied"):
        await reply(desk, card, "allow")

    await desk.connection.authority.attach(desk.actor, desk.ref)
    desk.connection.actor = SessionActor("owner", str(desk.root), frozenset({"session:read"}), "phone")
    for call in (reply(desk, card, "allow"), bots(desk.connection, None, {}),
                 set_(desk.connection, None, {"connector": "github", "bot": "default", "allowed": True})):
        with pytest.raises(AuthorityRefusal, match="permission_denied"):
            await call
    assert not grants.bots()["default"].allowed


async def test_an_unreadable_record_refuses_the_settings_page_and_says_so(desk):
    record.record_path().write_text("{")
    rows = await bots(desk.connection, None, {})
    assert rows["readable"] is False and all(row["allowed_count"] == 0 for row in rows["bots"])


async def test_turning_one_app_off_ends_all_apps_and_keeps_the_others(desk):
    desk.servers(desk.root, {"github": GITHUB, "housekit": {"url": "https://house.example/mcp"}})
    grants.set_all_apps("helper", True)
    await set_(desk.connection, None, {"connector": "github", "bot": "helper", "allowed": False})
    assert grants.bots()["helper"] == BotAccess(allowed=frozenset({"housekit"}))


async def test_a_denied_card_says_so_once_and_answers_do_not_repeat(desk):
    await desk.connection.authority.attach(desk.actor, desk.ref)
    ask("github", "To read issues.", asked_directly=True)
    card = await shown_card(desk)
    assert await reply(desk, card, Decision.DENY) == {"status": "denied"}
    assert await reply(desk, card, Decision.ALLOW) == {"status": "already_resolved"}
    await asyncio.sleep(0)
    await connector_requests.sweep(desk.connection.authority)
    assert len([text for text in desk.sent if "Answer: denied" in text]) >= 1
    assert not grants.bots()["default"].allowed
