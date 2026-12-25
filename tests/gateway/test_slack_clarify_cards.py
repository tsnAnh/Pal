import asyncio
import html
import re
from unittest.mock import AsyncMock, MagicMock

import pytest

from tests.gateway.test_slack_clarify_buttons import _attach_auth_runner, _clear_clarify_state, _make_adapter
from approval import clarify_gateway as cm
from tests._fixtures.locale_overlay import write_overlay

OWNER, MEMBER, STRANGER = "U_OWNER", "U_MEMBER", "U_STRANGER"
OWNER_ONLY = {"requester_id": OWNER, "requester_name": "olive", "chat_type": "group", "approvers": []}


@pytest.fixture(autouse=True)
def _clean():
    _clear_clarify_state()
    yield
    _clear_clarify_state()


def _adapter():
    adapter = _make_adapter()
    _attach_auth_runner(adapter, auth_fn=lambda source: source.user_id != STRANGER)
    client = adapter._team_clients["T1"]
    client.chat_postMessage = AsyncMock(return_value={"ts": "5.5", "channel": "C1"})
    client.chat_update, client.chat_postEphemeral, client.views_open = AsyncMock(), AsyncMock(), AsyncMock()
    return adapter, client


async def _ask(adapter, client, choices, clarify_id="cid", question="Which one?", authority=None):
    cm.register(clarify_id, "sk", question, choices, authority={} if authority is None else authority)
    result = await adapter.send_clarify(
        chat_id="C1", question=question, choices=choices, clarify_id=clarify_id, session_key="sk")
    assert result.success
    return client.chat_postMessage.call_args.kwargs["blocks"]


def _body(user_id, blocks=(), trigger_id="trig-1"):
    return {"team": {"id": "T1"}, "user": {"id": user_id, "name": user_id.lower()}, "channel": {"id": "C1"},
            "message": {"ts": "5.5", "blocks": list(blocks)}, "trigger_id": trigger_id}


async def _click(adapter, user_id, action, blocks=(), **body):
    await adapter._handle_clarify_action(AsyncMock(), _body(user_id, blocks, **body), action)


def _other(clarify_id="cid"):
    return {"action_id": "hermes_clarify_other", "value": f"{clarify_id}|other"}


async def _submit(adapter, client, user_id, text):
    view = client.views_open.call_args.kwargs["view"]
    block = view["blocks"][0]
    state = {"values": {block["block_id"]: {block["element"]["action_id"]: {"value": text}}}}
    view = dict(view, state=state)
    ack = AsyncMock()
    await adapter._handle_clarify_submit(
        ack, {"team": {"id": "T1"}, "user": {"id": user_id, "name": user_id.lower()}, "view": view}, view)
    return ack


def _modal_error(ack):
    assert ack.await_args.kwargs["response_action"] == "errors"
    return next(iter(ack.await_args.kwargs["errors"].values()))


def _no_actions(blocks):
    return all(block["type"] != "actions" for block in blocks)


def _skip(clarify_id="cid"):
    return {"action_id": "hermes_clarify_skip", "value": f"{clarify_id}|skip"}


def _sections(blocks):
    return [block["text"]["text"] for block in blocks if block["type"] == "section"]


def _elements(blocks):
    return [element for block in blocks if block["type"] == "actions" for element in block["elements"]]


def _intact(text):
    return not re.search(r"&(?!lt;|gt;|amp;)", text)


@pytest.mark.asyncio
async def test_only_a_marked_recommended_first_choice_is_primary():
    adapter, client = _adapter()
    blocks = await _ask(adapter, client, ["staging (Recommended)", "production"])
    buttons = blocks[1]["elements"]
    assert [button["action_id"] for button in buttons] == [
        "hermes_clarify_choice_0", "hermes_clarify_choice_1", "hermes_clarify_other", "hermes_clarify_skip"]
    assert buttons[0]["text"]["text"] == "staging (Recommended)" and buttons[0]["style"] == "primary"
    assert all("style" not in button for button in buttons[1:])

    blocks = await _ask(adapter, client, ["staging", "production (Recommended)"], clarify_id="cid2")
    assert all("style" not in button for button in blocks[1]["elements"])
    assert adapter.renders_clarify_buttons is True


@pytest.mark.asyncio
async def test_more_than_five_choices_become_a_select_that_resolves():
    adapter, client = _adapter()
    choices = [f"region-{n}" for n in range(1, 7)]
    blocks = await _ask(adapter, client, choices)
    assert [block["type"] for block in blocks] == ["section", "actions"]
    assert "region-1" not in blocks[0]["text"]["text"]
    select, other, skip = blocks[1]["elements"]
    assert (select["type"], select["action_id"]) == ("static_select", "hermes_clarify_select")
    assert [option["value"] for option in select["options"]] == [f"cid|{n}" for n in range(6)]
    assert all(len(option["text"]["text"]) <= 75 for option in select["options"])
    assert (other["action_id"], skip["action_id"]) == ("hermes_clarify_other", "hermes_clarify_skip")

    await _click(adapter, MEMBER, {"action_id": "hermes_clarify_select", "selected_option": select["options"][5]}, blocks)

    assert cm._entries["cid"].response == "region-6"
    assert _no_actions(client.chat_update.call_args.kwargs["blocks"])


@pytest.mark.asyncio
async def test_a_select_lists_its_options_only_when_one_would_be_cut_off():
    adapter, client = _adapter()
    choices = [f"region-{n}" for n in range(1, 6)] + ["x" * 90]
    blocks = await _ask(adapter, client, choices)
    assert all(f"{n}. {label}" in blocks[0]["text"]["text"] for n, label in enumerate(choices, 1))


@pytest.mark.asyncio
async def test_open_ended_question_is_a_card_that_typed_text_still_answers():
    adapter, client = _adapter()
    blocks = await _ask(adapter, client, None, question="Name <it> & ship?")
    assert [block["type"] for block in blocks] == ["section", "actions"]
    assert "Name &lt;it&gt; &amp; ship?" in blocks[0]["text"]["text"]
    assert [element["action_id"] for element in blocks[1]["elements"]] == [
        "hermes_clarify_other", "hermes_clarify_skip"]
    assert cm.get_pending_for_session("sk").clarify_id == "cid"
    assert cm.attempt_text_response("cid", "typed answer") == cm.TEXT_RESOLVED


@pytest.mark.asyncio
async def test_other_opens_a_modal_and_its_submit_answers_the_same_clarify():
    adapter, client = _adapter()
    blocks = await _ask(adapter, client, ["a", "b"])

    await _click(adapter, MEMBER, _other(), blocks)

    opened = client.views_open.call_args.kwargs
    view = opened["view"]
    element = view["blocks"][0]["element"]
    assert opened["trigger_id"] == "trig-1" and view["callback_id"] == "hermes_clarify_submit"
    assert (element["type"], element["multiline"]) == ("plain_text_input", True)
    assert view["blocks"][0]["label"]["text"] == "Which one?" and len(view["title"]["text"]) <= 24
    client.chat_update.assert_not_awaited()
    assert cm._entries["cid"].awaiting_text is False

    ack = await _submit(adapter, client, MEMBER, "  <!channel> & more  ")

    ack.assert_awaited_once_with()
    assert cm._entries["cid"].response == "<!channel> & more"
    updated = client.chat_update.call_args.kwargs
    assert (updated["channel"], updated["ts"]) == ("C1", "5.5") and _no_actions(updated["blocks"])
    shown = updated["blocks"][-1]["elements"][0]["text"]
    assert "u_member" in shown and "&lt;!channel&gt; &amp; more" in shown
    assert "<!channel>" not in repr(client.chat_update.call_args)


@pytest.mark.asyncio
async def test_long_answers_are_clipped_without_breaking_an_entity():
    adapter, client = _adapter()
    await _ask(adapter, client, None)
    await _click(adapter, MEMBER, _other())

    await _submit(adapter, client, MEMBER, "<" * 3000)

    assert cm._entries["cid"].response == "<" * 3000
    shown = client.chat_update.call_args.kwargs["blocks"][-1]["elements"][0]["text"]
    assert len(shown) <= 3000 and shown.endswith("…")
    assert not re.search(r"&(?!lt;|gt;|amp;)", shown)


@pytest.mark.asyncio
async def test_skip_typed_into_the_modal_skips_the_question():
    adapter, client = _adapter()
    await _ask(adapter, client, None)
    await _click(adapter, MEMBER, _other())

    await _submit(adapter, client, MEMBER, " Skip ")

    assert cm._entries["cid"].response == cm.SKIPPED


@pytest.mark.asyncio
async def test_a_choice_is_escaped_when_the_card_shows_it():
    adapter, client = _adapter()
    blocks = await _ask(adapter, client, ["<!here> & now", "later"])

    await _click(adapter, MEMBER, {"action_id": "hermes_clarify_choice_0", "value": "cid|0"}, blocks)

    assert cm._entries["cid"].response == "<!here> & now"
    shown = client.chat_update.call_args.kwargs["blocks"][-1]["elements"][0]["text"]
    assert "&lt;!here&gt; &amp; now" in shown


@pytest.mark.asyncio
@pytest.mark.parametrize("intruder", [STRANGER, MEMBER])
async def test_a_refused_user_is_told_privately_and_the_clarify_stays_pending(intruder):
    adapter, client = _adapter()
    blocks = await _ask(adapter, client, ["a", "b"], authority=OWNER_ONLY)

    for action in ({"action_id": "hermes_clarify_choice_0", "value": "cid|0"},
                   {"action_id": "hermes_clarify_select", "selected_option": {"value": "cid|1"}}, _other(), _skip()):
        client.chat_postEphemeral.reset_mock()
        await _click(adapter, intruder, action, blocks)
        sent = client.chat_postEphemeral.await_args.kwargs
        assert sent["user"] == intruder and "olive" in sent["text"]
    client.views_open.assert_not_awaited()
    client.chat_update.assert_not_awaited()

    await _click(adapter, OWNER, _other(), blocks)
    ack = await _submit(adapter, client, intruder, "hijack")

    assert "olive" in _modal_error(ack)
    client.chat_update.assert_not_awaited()
    assert not cm._entries["cid"].event.is_set()
    await _submit(adapter, client, OWNER, "mine")
    assert cm._entries["cid"].response == "mine"


@pytest.mark.asyncio
async def test_double_submit_and_a_late_click_answer_once():
    adapter, client = _adapter()
    blocks = await _ask(adapter, client, ["a", "b"])
    await _click(adapter, MEMBER, _other(), blocks)

    await _submit(adapter, client, MEMBER, "first")
    again = await _submit(adapter, client, MEMBER, "second")
    await _click(adapter, MEMBER, {"action_id": "hermes_clarify_choice_0", "value": "cid|0"}, blocks)
    client.views_open.reset_mock()
    await _click(adapter, MEMBER, _other(), blocks)

    assert _modal_error(again)
    assert cm._entries["cid"].response == "first"
    assert client.chat_update.await_count == 1
    client.views_open.assert_not_awaited()


@pytest.mark.asyncio
async def test_blank_submit_keeps_the_question_open():
    adapter, client = _adapter()
    await _ask(adapter, client, None)
    await _click(adapter, MEMBER, _other())

    ack = await _submit(adapter, client, MEMBER, "   ")

    assert _modal_error(ack)
    assert not cm._entries["cid"].event.is_set()
    client.chat_update.assert_not_awaited()


@pytest.mark.asyncio
async def test_submit_after_the_clarify_ended_shows_expired():
    adapter, client = _adapter()
    await _ask(adapter, client, None)
    await _click(adapter, MEMBER, _other())
    cm.clear_session("sk")

    ack = await _submit(adapter, client, MEMBER, "late")

    assert "expired" in _modal_error(ack)
    assert "expired" in client.chat_update.call_args.kwargs["text"]
    assert _no_actions(client.chat_update.call_args.kwargs["blocks"])


@pytest.mark.asyncio
async def test_a_retired_card_refuses_the_open_modal_and_escapes_the_notice():
    adapter, client = _adapter()
    await _ask(adapter, client, ["a", "b"])
    await _click(adapter, MEMBER, _other())

    await adapter.retire_clarify_card("cid", "answered: <!channel>")
    ack = await _submit(adapter, client, MEMBER, "late")

    assert _modal_error(ack)
    assert not cm._entries["cid"].event.is_set()
    assert client.chat_update.await_count == 1
    assert client.chat_update.call_args.kwargs["text"] == "answered: &lt;!channel&gt;"


@pytest.mark.asyncio
@pytest.mark.parametrize("trigger_id,failure", [("trig-1", RuntimeError("expired_trigger_id")), ("", None)])
async def test_other_falls_back_to_a_typed_answer_when_no_modal_opens(trigger_id, failure):
    adapter, client = _adapter()
    client.views_open = AsyncMock(side_effect=failure)
    blocks = await _ask(adapter, client, ["a", "b"])

    await _click(adapter, MEMBER, _other(), blocks, trigger_id=trigger_id)

    assert cm.get_pending_for_session("sk").awaiting_text is True
    assert "awaiting" in client.chat_update.call_args.kwargs["text"].lower()
    assert _no_actions(client.chat_update.call_args.kwargs["blocks"])


def test_every_card_control_has_a_registered_handler():
    adapter, _client = _adapter()
    adapter._app = MagicMock()

    adapter._register_bolt_handlers()

    actions = [call.args[0] for call in adapter._app.action.call_args_list]
    for action_id in (
            "hermes_clarify_choice_0", "hermes_clarify_select", "hermes_clarify_other", "hermes_clarify_skip"):
        assert any(action_id == a or (isinstance(a, re.Pattern) and a.match(action_id)) for a in actions)
    assert "hermes_clarify_submit" in [call.args[0] for call in adapter._app.view.call_args_list]


@pytest.mark.asyncio
@pytest.mark.parametrize("question", ["<&> " * 1500 + "end", "&" * 2000, "x" + "<" * 4000])
async def test_a_long_open_ended_question_stays_one_card_with_the_whole_text(question):
    adapter, client = _adapter()
    adapter.send = AsyncMock()

    blocks = await _ask(adapter, client, None, question=question)

    sections = _sections(blocks)
    assert len(sections) > 1 and all(0 < len(section) <= 3000 and _intact(section) for section in sections)
    assert "".join(sections) == f"\u2753 {html.escape(question, quote=False)}"
    assert [block["type"] for block in blocks] == ["section"] * len(sections) + ["actions"]
    assert len(client.chat_postMessage.call_args.kwargs["text"]) <= 3000
    adapter.send.assert_not_awaited()


@pytest.mark.asyncio
async def test_a_question_past_the_block_limit_is_cut_and_keeps_its_buttons():
    adapter, client = _adapter()

    blocks = await _ask(adapter, client, None, question="q" * 200_000)

    assert len(blocks) == 50 and blocks[-1]["type"] == "actions"
    assert _sections(blocks)[-1].endswith("\u2026") and all(len(section) <= 3000 for section in _sections(blocks))


@pytest.mark.asyncio
@pytest.mark.parametrize("ending", ["retire", "skip", "typed_fallback", "submit"])
async def test_a_long_card_is_rewritten_into_one_clipped_section(ending):
    adapter, client = _adapter()
    blocks = await _ask(adapter, client, None, question="<&> " * 1500)

    if ending == "retire":
        await adapter.retire_clarify_card("cid", "expired notice")
    elif ending == "skip":
        await _click(adapter, MEMBER, _skip(), blocks)
    elif ending == "typed_fallback":
        await _click(adapter, MEMBER, _other(), blocks, trigger_id="")
    else:
        await _click(adapter, MEMBER, _other(), blocks)
        await _submit(adapter, client, MEMBER, "answer")

    rewritten = client.chat_update.call_args.kwargs["blocks"]
    (section,) = _sections(rewritten)
    assert len(section) <= 3000 and section.endswith("\u2026") and _intact(section[:-1])
    assert section.startswith("\u2753 &lt;&amp;&gt;") and _no_actions(rewritten)


@pytest.mark.asyncio
async def test_a_payload_section_slack_re_escaped_past_the_cap_is_clipped():
    adapter, client = _adapter()
    await _ask(adapter, client, ["a", "b"])
    echoed = [{"type": "section", "text": {"type": "mrkdwn", "text": "&amp;" * 700}}]

    await _click(adapter, MEMBER, _skip(), echoed)

    (section,) = _sections(client.chat_update.call_args.kwargs["blocks"])
    assert len(section) <= 3000 and section.endswith("&amp;\u2026")


@pytest.mark.asyncio
@pytest.mark.parametrize("count", [0, 2, 4, 5, 8])
async def test_every_card_carries_other_and_skip_in_blocks_of_at_most_five(count):
    adapter, client = _adapter()
    choices = [f"c{n}" for n in range(count)]

    blocks = await _ask(adapter, client, choices or None)

    assert all(len(block["elements"]) <= 5 for block in blocks if block["type"] == "actions")
    ids = [element["action_id"] for element in _elements(blocks)]
    assert ids[-2:] == ["hermes_clarify_other", "hermes_clarify_skip"]
    assert len(ids) == (count if count <= 5 else 1) + 2 and len(set(ids)) == len(ids)
    assert _elements(blocks)[-1]["value"] == "cid|skip"
    assert adapter.renders_clarify_skip is True


@pytest.mark.asyncio
async def test_skip_resolves_once_and_rewrites_the_card_without_buttons():
    adapter, client = _adapter()
    blocks = await _ask(adapter, client, ["a", "b"])

    await asyncio.gather(
        _click(adapter, MEMBER, _skip(), blocks), _click(adapter, OWNER, _skip(), blocks))
    await _click(adapter, MEMBER, {"action_id": "hermes_clarify_choice_0", "value": "cid|0"}, blocks)

    assert cm._entries["cid"].response == cm.SKIPPED
    assert client.chat_update.await_count == 1
    rewritten = client.chat_update.call_args.kwargs["blocks"]
    assert _no_actions(rewritten) and "u_member skipped" in rewritten[-1]["elements"][0]["text"]


@pytest.mark.asyncio
async def test_skip_on_an_ended_clarify_shows_expired():
    adapter, client = _adapter()
    blocks = await _ask(adapter, client, None)
    cm.clear_session("sk")

    await _click(adapter, MEMBER, _skip(), blocks)

    assert "expired" in client.chat_update.call_args.kwargs["text"]


@pytest.mark.asyncio
async def test_skip_button_and_outcome_are_translated(monkeypatch):
    language = "de"
    write_overlay(language, {"platform.shared.clarify.skip": "Überspringen",
                             "platform.shared.clarify.skipped": "{user} übersprungen"})
    shown = {}
    for lang in ("en", language):
        monkeypatch.setenv("HERMES_LANGUAGE", lang)
        _clear_clarify_state()
        adapter, client = _adapter()
        blocks = await _ask(adapter, client, None)
        await _click(adapter, MEMBER, _skip(), blocks)
        shown[lang] = (_elements(blocks)[-1]["text"]["text"], client.chat_update.call_args.kwargs["text"])

    label, outcome = shown[language]
    assert label != shown["en"][0] and "platform." not in label
    assert outcome != shown["en"][1] and "u_member" in outcome and "{user}" not in outcome


@pytest.mark.asyncio
@pytest.mark.parametrize("mention", ["<!channel>", "<!here>", "<!everyone>", "<!subteam^S1>", "<@U_STRANGER>"])
async def test_question_text_never_posts_a_live_mention(mention):
    adapter, client = _adapter()

    await _ask(adapter, client, [f"Yes {mention}", "No"], question=f"Ping {mention}?")

    posted = client.chat_postMessage.call_args.kwargs
    parsed = [posted["text"], *_sections(posted["blocks"])]
    assert parsed and not any("<!" in text or "<@" in text for text in parsed)


REQUESTER, OUTSIDER = "U0REQ0001", "U0OUT0001"
CHANNEL_ASKER = {"requester_id": REQUESTER, "requester_name": "olive", "chat_type": "group", "approvers": ["*"]}


def _tags(client):
    posted = client.chat_postMessage.call_args.kwargs
    return sorted(set(re.findall(r"<[@!][^>]*>", " ".join([posted["text"], *_sections(posted["blocks"])]))))


async def _ask_in(adapter, client, authority, chat_id="C1", question="Which one?", metadata=None):
    cm.register("cid", "sk", question, ["A", "B"], authority=authority)
    result = await adapter.send_clarify(chat_id=chat_id, question=question, choices=["A", "B"], clarify_id="cid",
                                        session_key="sk", metadata=metadata)
    assert result.success


@pytest.mark.asyncio
async def test_a_channel_card_tags_only_the_requester_and_stays_in_their_thread():
    adapter, client = _adapter()

    await _ask_in(adapter, client, CHANNEL_ASKER, metadata={"thread_id": "9.9"})

    assert _tags(client) == [f"<@{REQUESTER}>"]
    assert client.chat_postMessage.call_args.kwargs["thread_ts"] == "9.9"


@pytest.mark.asyncio
@pytest.mark.parametrize("mention", ["<!channel>", "<!here>", "<!everyone>", "<!subteam^S1>", f"<@{OUTSIDER}>"])
async def test_question_text_adds_no_tag_beside_the_requesters(mention):
    adapter, client = _adapter()

    await _ask_in(adapter, client, CHANNEL_ASKER, question=f"Ping {mention}?")

    assert _tags(client) == [f"<@{REQUESTER}>"]


@pytest.mark.asyncio
@pytest.mark.parametrize("authority, chat_id", [
    ({}, "C1"),
    ({**CHANNEL_ASKER, "requester_id": ""}, "C1"),
    ({**CHANNEL_ASKER, "requester_id": "<!channel>"}, "C1"),
    ({**CHANNEL_ASKER, "requester_id": f"{REQUESTER}> <!here"}, "C1"),
    ({**CHANNEL_ASKER, "requester_id": OUTSIDER}, "C1"),
    ({**CHANNEL_ASKER, "chat_type": "dm"}, "C1"),
], ids=["no-authority", "no-requester", "broadcast-id", "injected-id", "not-admitted", "dm"])
async def test_a_card_that_cannot_name_an_admitted_requester_posts_untagged(authority, chat_id):
    adapter, client = _adapter()
    _attach_auth_runner(adapter, auth_fn=lambda source: source.user_id != OUTSIDER)

    await _ask_in(adapter, client, authority, chat_id=chat_id)

    assert _tags(client) == []


def test_a_direct_message_channel_is_never_tagged():
    adapter, _ = _adapter()
    cm.register("cid", "sk", "Which one?", ["A", "B"], authority=CHANNEL_ASKER)

    assert adapter._requester_tag("cid", "D1", None) == ""


@pytest.mark.asyncio
async def test_the_turns_own_sender_is_the_one_tagged_when_the_clarify_records_no_authority():
    from gateway.session_context import clear_session_vars, set_session_vars
    adapter, client = _adapter()
    tokens = set_session_vars(platform="slack", chat_id="C1", chat_type="group", user_id=REQUESTER, user_name="olive")
    try:
        cm.register("cid", "sk", "Which one?", ["A", "B"])
        await adapter.send_clarify(chat_id="C1", question="Which one?", choices=["A", "B"], clarify_id="cid",
                                   session_key="sk")
    finally:
        clear_session_vars(tokens)

    assert _tags(client) == [f"<@{REQUESTER}>"]
