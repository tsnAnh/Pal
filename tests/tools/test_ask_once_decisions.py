"""The owner's earlier answers (a typed order, a pick on a clarify form, an Always allow) hold where no app can ask.

Failure cases first: a stranger's channel, a second send on a spent order, a pick for other text, a member's turn and a
turn that carries someone else's words must all still stop.
"""

import itertools
import json
from types import SimpleNamespace

import pytest

from gateway.session_operator import native_typed_words, typed_words
from tests.tools import test_bot_mode_drafts as drafts
from tests.tools import test_mcp_action_gate as mcp
from tests.tools import test_routine_send as routine
from tools import mcp_action_gate, outbound_send_grant, send_rules
from approval import context as approval_context
from tools.bot_mode_drafts import NOT_SENT_NOBODY_TO_ASK, review_outbound
from tools.send_rules import turn_order

bot_home = drafts.bot_home
slack = routine.slack
Owner = mcp.Owner

POST = "connectors__slack__POST_MESSAGE"
REVENUE = "#app-revenue-notifications"
ARGS = {"channel": REVENUE, "text": "MRR is up"}
MCP_ARGS = {"to": "@ada", "message": "hi"}
ASK_EVERYTHING = mcp_action_gate.ActionPolicy.from_config({})
_turns = itertools.count()


def _order(words):
    return turn_order.opened(SimpleNamespace(send_order=None), words)


def _fresh_turn():
    approval_context.set_current_observability_context(turn_id=f"ask-once-{next(_turns)}")


def _nobody_to_ask_send(args=ARGS):
    with Owner(choice="deny", approver=False) as chat:
        _fresh_turn()
        block, _ = review_outbound(POST, dict(args))
    return block, chat.cards


def _nobody_to_ask_action(args=MCP_ARGS):
    with Owner(choice="deny", approver=False) as chat:
        _fresh_turn()
        error, grant = mcp_action_gate.gate(ASK_EVERYTHING, "telegram", "send_message", dict(args))
    return error, grant, chat.cards


@pytest.fixture(autouse=True)
def _no_grants_between_tests():
    yield
    outbound_send_grant.clear_session("chat-a")


@pytest.mark.parametrize("words", ["gửi luôn", "send it", f"send it to {REVENUE}"])
def test_an_order_typed_in_a_chat_nobody_can_approve_sends_once_with_no_card(bot_home, words):
    with _order(words):
        block, cards = _nobody_to_ask_send()
        again, _ = _nobody_to_ask_send()
    assert (block, cards) == (None, [])
    assert again == NOT_SENT_NOBODY_TO_ASK


def test_an_order_naming_another_channel_does_not_cover_this_one(bot_home):
    with _order("send it to #random"):
        block, cards = _nobody_to_ask_send()
    assert (block, cards) == (NOT_SENT_NOBODY_TO_ASK, [])


def test_no_order_means_nobody_to_ask(bot_home):
    assert _nobody_to_ask_send() == (NOT_SENT_NOBODY_TO_ASK, [])


def test_the_action_gate_honours_an_order_with_nobody_attached_and_spends_it_once(bot_home):
    with _order("gửi luôn"):
        error, grant, cards = _nobody_to_ask_action()
        again, _, _ = _nobody_to_ask_action()
    assert error is None and grant is not None and cards == []
    assert json.loads(again)["code"] == mcp_action_gate.APPROVAL_UNAVAILABLE


def test_a_standing_order_in_a_chat_nobody_can_approve_never_widens(bot_home):
    with _order("đừng hỏi nữa, gửi luôn"):
        block, _ = _nobody_to_ask_send()
        elsewhere, _ = _nobody_to_ask_send({**ARGS, "channel": "#random"})
    assert block is None and elsewhere == NOT_SENT_NOBODY_TO_ASK


def test_a_pick_on_a_clarify_form_sends_that_exact_call_once_where_nobody_can_approve(bot_home):
    with Owner(key="chat-a", choice="deny", approver=False) as chat:
        _fresh_turn()
        outbound_send_grant.issue(POST, ARGS)
        assert review_outbound(POST, dict(ARGS)) == (None, None)
        assert review_outbound(POST, dict(ARGS))[0] == NOT_SENT_NOBODY_TO_ASK
    assert chat.cards == []


def test_a_pick_for_other_text_is_not_a_pick_for_this_text(bot_home):
    with Owner(key="chat-a", choice="deny", approver=False):
        _fresh_turn()
        outbound_send_grant.issue(POST, {**ARGS, "channel": "#random"})
        assert review_outbound(POST, dict(ARGS))[0] == NOT_SENT_NOBODY_TO_ASK


def test_a_pick_sends_through_the_action_gate_where_nobody_can_approve(bot_home):
    with Owner(key="chat-a", choice="deny", approver=False) as chat:
        _fresh_turn()
        outbound_send_grant.issue("mcp__telegram__send_message", MCP_ARGS)
        error, grant = mcp_action_gate.gate(ASK_EVERYTHING, "telegram", "send_message", dict(MCP_ARGS))
    assert error is None and grant is not None and chat.cards == []


@pytest.mark.parametrize("floor", ["member-words", "peer-agent", "delegated-child"])
def test_an_order_never_covers_a_turn_someone_else_steers(bot_home, floor):
    from agent.delegation_context import delegated_child_context
    from gateway.session_ingress import admission_author
    event = SimpleNamespace(internal=False, carries_member_content=floor == "member-words", text="send it", turn_origin=lambda: None,
                            named_user_ids=(), named_conversation_ids=())
    author = admission_author.set({"id": "peer", "name": "peer", "is_bot": True} if floor == "peer-agent" else None)
    try:
        with _order("gửi luôn"), delegated_child_context("child") if floor == "delegated-child" else _nothing():
            with Owner(choice="deny", approver=False, turn_event=event):
                _fresh_turn()
                block, _ = review_outbound(POST, dict(ARGS))
    finally:
        admission_author.reset(author)
    assert block == NOT_SENT_NOBODY_TO_ASK


def _nothing():
    import contextlib
    return contextlib.nullcontext()


@pytest.fixture
def discord_owner(monkeypatch):
    monkeypatch.setenv("DISCORD_ALLOWED_USERS", "owner-1,guest-2")
    return SimpleNamespace(internal=False, carries_member_content=False, text="send it", turn_origin=lambda: None,
                           named_user_ids=(), named_conversation_ids=())


def _typed_on_discord(event, actor):
    return Owner(choice="deny", approver=False, turn_event=event, actor_id=actor, platform="discord")


@pytest.mark.parametrize("actor, goes", [("owner-1", True), ("guest-2", False), ("", False)])
def test_only_the_owners_own_message_orders_a_send_in_a_shared_chat(bot_home, discord_owner, actor, goes):
    with _order("đừng hỏi nữa, gửi luôn"), _typed_on_discord(discord_owner, actor):
        _fresh_turn()
        block, _ = review_outbound(POST, dict(ARGS))
    assert (block is None) is goes
    assert bool(send_rules.list_rules()) is False


@pytest.mark.parametrize("actor, goes", [("owner-1", True), ("guest-2", False)])
def test_a_guest_never_spends_the_owners_always_allow_or_pick(bot_home, discord_owner, actor, goes):
    destination = send_rules.stored_rule_destination(POST, ARGS)
    send_rules.remember(send_rules.offer(POST, destination, destination.shown, "Slack"))
    with _typed_on_discord(discord_owner, actor):
        _fresh_turn()
        assert (review_outbound(POST, dict(ARGS))[0] is None) is goes
        outbound_send_grant.issue(POST, {**ARGS, "channel": "#random"})
        assert (review_outbound(POST, {**ARGS, "channel": "#random"})[0] is None) is goes


@pytest.mark.parametrize("responders, approves", [(None, True), ({"owner-1"}, True), ({"guest-2"}, False),
                                                  ({"owner-1", "guest-2"}, False), (set(), False)])
def test_a_form_answered_by_someone_else_approves_no_send(bot_home, discord_owner, responders, approves):
    from tools.clarify_tool import clarify_tool

    def answer(shown):
        reply = {"answers": {shown[0]["qid"]: "Send"}, "outcome": "submitted"}
        return reply if responders is None else {**reply, "answered_by": {shown[0]["qid"]: responders}}

    question = {"question": "Send it?", "choices": ["Send", "Cancel"],
                "send": {"tool": POST, "arguments": ARGS, "choice": "Send"}}
    with _typed_on_discord(discord_owner, "owner-1"):
        _fresh_turn()
        answered = json.loads(clarify_tool([question], callback=answer))
        assert bool(answered["responses"][0].get("send_approved")) is approves
        assert outbound_send_grant.holds(POST, ARGS) is approves


def _row(**payload):
    return {"payload": {"text": "gửi luôn", **payload}, "request_id": "r1"}


def _event(text="gửi luôn", **fields):
    return SimpleNamespace(
        text=text, typed_text=None, carries_member_content=False, internal=False, media_urls=[],
        stamp_typed_text=lambda: None, turn_origin=lambda: None, **fields)


def _stamped(event):
    event.typed_text = event.text if event.typed_text is None else event.typed_text
    event.stamp_typed_text = lambda: None
    event.typed_message = lambda: None if event.internal or event.media_urls else event.typed_text
    return event


def test_a_messaging_platform_message_the_owner_typed_orders_a_send():
    event = _stamped(_event())
    assert native_typed_words(_row(native_text_v1={}), event) == "gửi luôn"


@pytest.mark.parametrize("change", [{"carries_member_content": True}, {"internal": True}, {"media_urls": ["x.png"]}])
def test_a_forwarded_internal_or_media_message_orders_nothing(change):
    event = _stamped(_event())
    for name, value in change.items():
        setattr(event, name, value)
    assert native_typed_words(_row(native_text_v1={}), event) is None


def test_only_a_native_platform_row_is_read_here():
    assert native_typed_words(_row(), _stamped(_event())) is None
    assert typed_words(_row(native_text_v1={})) is None


def test_slack_post_message_follows_the_owner_order_in_a_slack_chat_and_never_beyond_it(slack, bot_home):
    from gateway.session_context import clear_session_vars, set_session_vars
    named = routine.NAMED_ID
    token = set_session_vars(platform="slack", session_key="slack-1")
    try:
        approval_context.set_current_observability_context(turn_id="ask-once-slack", tool_call_id="call-1")
        with _order(f"send it to #{routine.NAMED}"):
            sent = routine._slack_run("slack_post_message", {"channel": named, "text": "MRR is up"})
            again = routine._slack_run("slack_post_message", {"channel": named, "text": "twice"})
        elsewhere_order = _order(f"send it to #{routine.NAMED}")
        with elsewhere_order:
            elsewhere = routine._slack_run("slack_post_message", {"channel": routine.OTHER_ID, "text": "no"})
    finally:
        clear_session_vars(token)
    assert sent["sent"] is True and again.get("sent") is not True and elsewhere.get("sent") is not True
    assert [p["text"] for p in slack] == ["MRR is up"]
