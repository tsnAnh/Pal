"""A Discord clarify card releases its view and keeps its terminal state across edits and timeouts."""

import asyncio

import pytest

from tests.gateway.test_discord_clarify_buttons import _clear_clarify_state
from tests.gateway.test_discord_clarify_modal import MEMBER, _ask, _interaction
from approval import clarify_gateway as cm


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    for name in ("DISCORD_ALLOW_ALL_USERS", "GATEWAY_ALLOW_ALL_USERS", "GATEWAY_ALLOWED_USERS"):
        monkeypatch.delenv(name, raising=False)
    _clear_clarify_state()
    yield
    _clear_clarify_state()


@pytest.mark.asyncio
@pytest.mark.parametrize("edit_fails", [False, True])
async def test_click_records_the_answer_and_stops_the_view_even_if_the_interaction_edit_fails(edit_fails):
    adapter, view, message = await _ask(["a", "b"])
    interaction = _interaction(MEMBER, message)
    if edit_fails:
        interaction.response.edit_message.side_effect = RuntimeError("Discord unavailable")

    await view._resolve_choice(interaction, 1, "b")

    assert cm._entries["cid"].response == "b"
    assert view.resolved and view.is_finished()
    assert all(child.disabled for child in view.children)
    if edit_fails:
        interaction.response.defer.assert_awaited_once()
    else:
        interaction.response.defer.assert_not_awaited()
    await adapter.retire_clarify_card("cid", "late notice")
    message.edit.assert_not_awaited()


@pytest.mark.asyncio
async def test_ui_timeout_expires_the_card_without_answering_the_clarify_and_refuses_later_clicks():
    adapter, view, message = await _ask(["a", "b"])

    await view.on_timeout()

    assert not cm._entries["cid"].event.is_set() and cm._entries["cid"].response is None
    message.edit.assert_awaited_once()
    assert message.edit.await_args.kwargs["view"] is view
    assert "expired" in message.embeds[0].footer_text.lower()
    assert view.resolved and all(child.disabled for child in view.children)

    late = _interaction(MEMBER, message)
    await view._resolve_choice(late, 0, "a")
    late.response.send_message.assert_awaited_once()
    assert late.response.send_message.await_args.kwargs["ephemeral"] is True
    assert cm._entries["cid"].response is None

    await adapter.retire_clarify_card("cid", "second notice")
    message.edit.assert_awaited_once()


@pytest.mark.asyncio
async def test_ui_timeout_after_an_answer_keeps_the_answer_stamped():
    _adapter, view, message = await _ask(["a", "b"])
    answered = _interaction(MEMBER, message)

    await view._resolve_choice(answered, 0, "a")
    stamped = answered.response.edit_message.await_args.kwargs["embed"].footer_text
    await view.on_timeout()

    message.edit.assert_not_awaited()
    assert message.embeds[0].footer_text == stamped and "expired" not in stamped.lower()
    assert cm._entries["cid"].response == "a"


@pytest.mark.asyncio
async def test_retire_during_an_in_flight_ui_expiry_stamps_the_card_once():
    adapter, view, message = await _ask(["a", "b"])
    entered, release = asyncio.Event(), asyncio.Event()

    async def edit(**_kwargs):
        entered.set()
        await release.wait()

    message.edit.side_effect = edit
    expiry = asyncio.create_task(view.on_timeout())
    await asyncio.wait_for(entered.wait(), 5)
    retire = asyncio.create_task(adapter.retire_clarify_card("cid", "backend notice"))
    await asyncio.wait_for(retire, 5)
    release.set()
    await expiry

    message.edit.assert_awaited_once()
    assert "expired" in message.embeds[0].footer_text.lower()
