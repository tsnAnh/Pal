import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

from plugins.platforms.telegram import adapter as tg
from tests.gateway.test_telegram_clarify_buttons import _clear_clarify_state, _make_adapter
from approval import clarify_gateway as cm

OWNER_ONLY = {"requester_id": "42", "requester_name": "olive", "chat_type": "group", "approvers": []}


@pytest.fixture(autouse=True)
def _clean():
    _clear_clarify_state()
    yield
    _clear_clarify_state()


async def _ask(question="Pick <one>", multi_select=False):
    adapter = _make_adapter()
    adapter._bot.send_message = AsyncMock(
        return_value=MagicMock(message_id=100, chat_id=12345, message_thread_id=None))
    cm.register("cid", "sk", question, ["a", "b"], multi_select=multi_select)
    result = await adapter.send_clarify(
        chat_id="12345", question=question, choices=["a", "b"], clarify_id="cid", session_key="sk")
    assert result.success
    return adapter, adapter._bot.send_message.await_args.kwargs["text"]


@pytest.mark.asyncio
async def test_retire_removes_the_keyboard_and_appends_the_escaped_notice():
    adapter, sent = await _ask(multi_select=True)
    adapter._clarify_multi["cid"] = {0}

    await adapter.retire_clarify_card("cid", "answered: <b>x</b> & y")

    edit = adapter._bot.edit_message_text.await_args.kwargs
    assert (edit["chat_id"], edit["message_id"], edit["reply_markup"]) == (12345, 100, None)
    assert edit["text"].startswith(sent) and "Pick &lt;one&gt;" in edit["text"]
    assert "answered: &lt;b&gt;x&lt;/b&gt; &amp; y" in edit["text"]
    assert "cid" not in adapter._clarify_state and "cid" not in adapter._clarify_multi
    assert adapter.renders_clarify_buttons is True


@pytest.mark.asyncio
async def test_retire_over_the_message_limit_only_removes_the_keyboard():
    adapter, _sent = await _ask(question="q" * 4000)

    await adapter.retire_clarify_card("cid", "n" * 200)

    adapter._bot.edit_message_text.assert_not_awaited()
    assert adapter._bot.edit_message_reply_markup.await_args.kwargs == {
        "chat_id": 12345, "message_id": 100, "reply_markup": None}
    assert "cid" not in adapter._clarify_state


@pytest.mark.asyncio
async def test_retire_swallows_a_failed_edit_and_runs_once(caplog):
    adapter, _sent = await _ask()
    adapter._bot.edit_message_text = AsyncMock(side_effect=RuntimeError("message to edit not found"))

    await adapter.retire_clarify_card("cid", "expired")
    await adapter.retire_clarify_card("cid", "expired")
    await adapter.retire_clarify_card("unknown", "expired")

    adapter._bot.edit_message_text.assert_awaited_once()
    assert "clarify card" in caplog.text and "cid" not in adapter._clarify_state


@pytest.mark.asyncio
async def test_retire_after_a_tap_leaves_the_answer_on_the_card():
    adapter, _sent = await _ask()
    query = AsyncMock()
    query.message = MagicMock(chat_id=12345, message_id=100, message_thread_id=None, text="Pick")
    query.from_user = MagicMock(id="777", first_name="Tester")
    adapter._is_callback_user_authorized = lambda *a, **k: True
    await adapter._handle_clarify_callback(query, "cl:cid:0", adapter._callback_ctx(query))

    await adapter.retire_clarify_card("cid", "late notice")

    adapter._bot.edit_message_text.assert_not_awaited()
    adapter._bot.edit_message_reply_markup.assert_not_awaited()


@pytest.fixture
def keyboards(monkeypatch):
    monkeypatch.setattr(tg, "InlineKeyboardButton", lambda text, callback_data: (text, callback_data))
    monkeypatch.setattr(tg, "InlineKeyboardMarkup", lambda rows: [list(row) for row in rows])


async def _card(choices, multi_select=False, authority=None, clarify_id="cid"):
    adapter = _make_adapter()
    adapter._bot.send_message = AsyncMock(
        return_value=MagicMock(message_id=100, chat_id=12345, message_thread_id=None))
    cm.register(clarify_id, "sk", "Pick <one>", choices, multi_select=multi_select, authority=authority or {})
    result = await adapter.send_clarify(
        chat_id="12345", question="Pick <one>", choices=choices, clarify_id=clarify_id, session_key="sk")
    assert result.success
    adapter._is_callback_user_authorized = lambda *a, **k: True
    return adapter, adapter._bot.send_message.await_args.kwargs["reply_markup"]


def _tap_query(user_id="777", message_id=100):
    query = AsyncMock()
    query.message = MagicMock(
        chat_id=12345, message_id=message_id, message_thread_id=None, text="\u2753 Pick <one>")
    query.from_user = MagicMock(id=user_id, first_name=f"user{user_id}")
    return query


async def _press(adapter, query, token="skip"):
    await adapter._handle_clarify_callback(query, f"cl:cid:{token}", adapter._callback_ctx(query))
    return query


@pytest.mark.asyncio
@pytest.mark.parametrize("choices,multi_select,before", [
    (None, False, []),
    (["a (Recommended)", "b"], False, ["cl:cid:0", "cl:cid:1"]),
    (["a (Recommended)", "b"], True, ["cl:cid:t0", "cl:cid:t1"]),
])
async def test_every_card_carries_other_and_skip(keyboards, choices, multi_select, before):
    adapter, markup = await _card(choices, multi_select)

    data = [button[1] for row in markup for button in row]
    after = ["cl:cid:go"] if multi_select else []
    assert data == [*before, "cl:cid:other", "cl:cid:skip", *after]
    sent = adapter._bot.send_message.await_args.kwargs["text"]
    assert not choices or "1. a (Recommended)" in sent
    assert adapter.renders_clarify_skip is True


@pytest.mark.asyncio
async def test_skip_callback_data_fits_telegram_for_a_real_clarify_id(keyboards):
    import uuid

    clarify_id = uuid.uuid4().hex
    _adapter, markup = await _card(None, clarify_id=clarify_id)

    assert all(len(button[1].encode()) <= 64 for row in markup for button in row)


@pytest.mark.asyncio
@pytest.mark.parametrize("choices,multi_select", [(None, False), (["a", "b"], False), (["a", "b"], True)])
async def test_skip_resolves_once_and_removes_the_keyboard(choices, multi_select):
    adapter, _markup = await _card(choices, multi_select)

    async def admitted(*_args, **_kwargs):
        await asyncio.sleep(0)
        return True

    adapter._callback_authorized = admitted
    first, second = _tap_query(), _tap_query("778")

    await asyncio.gather(_press(adapter, first), _press(adapter, second))
    await _press(adapter, _tap_query(), "0")
    await adapter.retire_clarify_card("cid", "late notice")

    assert cm._entries["cid"].response == cm.SKIPPED
    edit = adapter._bot.edit_message_text.await_args.kwargs
    adapter._bot.edit_message_text.assert_awaited_once()
    assert (edit["chat_id"], edit["message_id"], edit["reply_markup"]) == (12345, 100, None)
    assert "Pick &lt;one&gt;" in edit["text"] and "user777 skipped" in edit["text"]
    first.answer.assert_awaited_once()
    second.answer.assert_awaited_once()
    second.edit_message_text.assert_not_awaited()
    assert "cid" not in adapter._clarify_state and "cid" not in adapter._clarify_multi


@pytest.mark.asyncio
async def test_a_refused_skip_matches_the_other_buttons():
    adapter, _markup = await _card(["a", "b"], authority=OWNER_ONLY)

    chosen = await _press(adapter, _tap_query(), "0")
    skipped = await _press(adapter, _tap_query())

    assert skipped.answer.await_args == chosen.answer.await_args
    assert skipped.answer.await_args.kwargs["show_alert"] is True
    assert not cm._entries["cid"].event.is_set() and "cid" in adapter._clarify_state
    adapter._bot.edit_message_text.assert_not_awaited()


@pytest.mark.asyncio
async def test_an_unadmitted_or_foreign_message_skip_is_ignored():
    adapter, _markup = await _card(None)
    foreign = await _press(adapter, _tap_query(message_id=999))
    adapter._is_callback_user_authorized = lambda *a, **k: False
    stranger = await _press(adapter, _tap_query())

    assert not cm._entries["cid"].event.is_set() and "cid" in adapter._clarify_state
    foreign.answer.assert_awaited_once()
    stranger.answer.assert_awaited_once()
    adapter._bot.edit_message_text.assert_not_awaited()


@pytest.mark.asyncio
async def test_skip_on_an_ended_clarify_shows_expired():
    adapter, _markup = await _card(None)
    cm.clear_session("sk")

    late = await _press(adapter, _tap_query())

    assert "expired" in late.edit_message_text.await_args.kwargs["text"]
    assert "cid" not in adapter._clarify_state


@pytest.mark.asyncio
async def test_other_on_an_open_ended_card_waits_for_typed_text():
    adapter, _markup = await _card(None)

    query = await _press(adapter, _tap_query(), "other")

    assert cm.get_pending_for_session("sk").awaiting_text is True
    edited = query.edit_message_text.await_args.kwargs
    assert edited["reply_markup"] is None and "<one>" not in edited["text"]
    assert cm.attempt_text_response("cid", "skip") == cm.TEXT_RESOLVED
    assert cm._entries["cid"].response == cm.SKIPPED
