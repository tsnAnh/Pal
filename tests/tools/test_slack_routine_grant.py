"""An already authorized Slack send reaches the transport once; everything outside its scope still asks.

Both entry paths run the native slack_post_message against a fake Slack transport: an owner routine in cron (the job
names the destination) and the owner's Bot Chat with a saved always-allow rule.
"""

import itertools
import logging

import pytest

from tests.tools import test_bot_mode_drafts as drafts
from tests.tools import test_mcp_action_gate as mcp
from tests.tools import test_routine_send as routine
from tools import send_rules
from approval import context as approval_context

bot_home = drafts.bot_home
slack = routine.slack
Owner = mcp.Owner
NAMED_ID, OTHER_ID = routine.NAMED_ID, routine.OTHER_ID
ARGS = {"channel": NAMED_ID, "text": "MRR is up"}
_turns = itertools.count()


@pytest.fixture(autouse=True)
def _info_logs(caplog):
    caplog.set_level(logging.INFO)


def _bot_chat_post(args, choice="deny"):
    with Owner(choice=choice) as chat:
        approval_context.set_current_observability_context(turn_id=f"turn-{next(_turns)}", tool_call_id="call-1")
        result = routine._slack_run("slack_post_message", dict(args))
    return result, chat.cards


def _cron_post(job, args, **kwargs):
    return routine._in_routine(
        job, lambda: (routine._slack_run("slack_post_message", dict(args)), routine._desk_sends()), **kwargs)


def test_a_saved_rule_sends_the_same_destination_once_and_every_other_send_asks(slack, bot_home):
    first, cards = _bot_chat_post(ARGS, "always")
    assert first["sent"] is True and cards[0]["choices"] == ["once", "always", "deny"] and len(slack) == 1
    [rule] = send_rules.list_rules()

    again, cards = _bot_chat_post({**ARGS, "text": "again"})
    assert again["sent"] is True and cards == [] and [p["text"] for p in slack] == ["MRR is up", "again"]

    for other in ({**ARGS, "channel": OTHER_ID}, {**ARGS, "thread_ts": "1.2"}):
        denied, cards = _bot_chat_post(other)
        assert denied["code"] == "approval_denied" and len(cards) == 1 and len(slack) == 2

    assert send_rules.revoke(rule.id)
    denied, cards = _bot_chat_post(ARGS)
    assert denied["code"] == "approval_denied" and len(cards) == 1 and len(slack) == 2


def _job(**fields):
    return routine._job(**fields)


ROUTINES = {
    "prompt-names-channel": (_job(), ARGS, True),
    "delivery-names-channel": (_job(prompt="Post revenue.", deliver=f"slack:{NAMED_ID}"), ARGS, True),
    "delivery-names-thread": (_job(prompt="Post revenue.", deliver=f"slack:{NAMED_ID}:1.5"),
                              {**ARGS, "thread_ts": "1.5"}, True),
    "other-channel": (_job(), {**ARGS, "channel": OTHER_ID}, False),
    "other-delivery": (_job(prompt="Post revenue.", deliver=f"slack:{OTHER_ID}"), ARGS, False),
    "other-thread": (_job(prompt="Post revenue.", deliver=f"slack:{NAMED_ID}:1.5"),
                     {**ARGS, "thread_ts": "9.9"}, False),
    "agent-created": (_job(created_by="agent"), ARGS, False),
    "no-provenance": ({k: v for k, v in _job().items() if k != "created_by"}, ARGS, False),
    "agent-edited-prompt": (_job(agent_edited_fields=["prompt"]), ARGS, False),
    "agent-set-delivery": (_job(prompt="Post revenue.", deliver=f"slack:{NAMED_ID}", agent_edited_fields=["deliver"]),
                           ARGS, False),
}


@pytest.mark.parametrize("owner_contact", [True, False], ids=["desk", "no-owner-contact"])
@pytest.mark.parametrize("name", ROUTINES)
def test_a_routine_posts_only_to_what_the_owner_wrote_and_only_once(slack, bot_home, monkeypatch, name, owner_contact):
    if not owner_contact:
        monkeypatch.delenv("SLACK_ALLOWED_USERS")
        monkeypatch.delenv("SLACK_HOME_CHANNEL")
    job, args, allowed = ROUTINES[name]
    result, desk = _cron_post(job, args)
    assert len(slack) == (1 if allowed else 0)
    assert (result.get("sent") is True) == allowed and (len(desk) == 0) == (allowed or not owner_contact)


def _always_allow_in_bot_chat(args=ARGS):
    posted, cards = _bot_chat_post(args, "always")
    assert posted["sent"] is True and len(cards) == 1


@pytest.mark.parametrize("owner_contact", [True, False], ids=["desk", "no-owner-contact"])
def test_a_stored_always_allow_covers_an_unattended_routine_that_does_not_name_the_channel(
        slack, bot_home, monkeypatch, owner_contact):
    _always_allow_in_bot_chat()
    if not owner_contact:
        monkeypatch.delenv("SLACK_ALLOWED_USERS")
        monkeypatch.delenv("SLACK_HOME_CHANNEL")
    result, desk = _cron_post(_job(prompt="Post revenue.", created_by="agent"), {**ARGS, "text": "later"})
    assert result["sent"] is True and desk == []
    assert [p["text"] for p in slack] == ["MRR is up", "later"]
    assert [rule.uses for rule in send_rules.list_rules()] == [1]


@pytest.mark.parametrize("owner_contact", [True, False], ids=["desk", "no-owner-contact"])
def test_a_stored_always_allow_never_widens_in_an_unattended_routine(slack, bot_home, monkeypatch, owner_contact):
    _always_allow_in_bot_chat()
    if not owner_contact:
        monkeypatch.delenv("SLACK_ALLOWED_USERS")
        monkeypatch.delenv("SLACK_HOME_CHANNEL")
    sent = len(slack)
    for args in ({**ARGS, "channel": OTHER_ID}, {**ARGS, "thread_ts": "1.2"},
                 {**ARGS, "text": "token " + "-".join(("xoxb", "1" * 10, "a" * 16))}):
        _cron_post(_job(prompt="Post revenue."), args)
    assert len(slack) == sent


def _web_turn(platform, **vars):
    from gateway.session_context import set_session_vars
    return set_session_vars(platform=platform, session_key=f"{platform}-1", **vars)


@pytest.mark.parametrize("platform", ["webhook", "api_server"])
def test_a_stored_always_allow_covers_a_webhook_wake_with_nobody_to_ask(slack, bot_home, platform):
    from gateway.session_context import clear_session_vars
    _always_allow_in_bot_chat()
    token = _web_turn(platform)
    try:
        approval_context.set_current_observability_context(turn_id="wake", tool_call_id="call-2")
        result = routine._slack_run("slack_post_message", {**ARGS, "text": "wake"})
        elsewhere = routine._slack_run("slack_post_message", {**ARGS, "channel": OTHER_ID})
    finally:
        clear_session_vars(token)
    assert result["sent"] is True and elsewhere.get("sent") is not True
    assert [p["text"] for p in slack] == ["MRR is up", "wake"]


@pytest.mark.parametrize("floor", ["member-words", "delegated-child"])
def test_the_floors_hold_for_a_stored_always_allow(slack, bot_home, floor):
    from agent.delegation_context import delegated_child_context
    from gateway.config import Platform
    from gateway.platforms.event import MessageEvent
    from gateway.session import SessionSource
    from gateway.session_context import clear_session_vars, set_session_vars
    _always_allow_in_bot_chat()
    source = SessionSource(platform=Platform("webhook"), chat_id="w", chat_type="dm", user_id="")
    event = MessageEvent(text="go", source=source, internal=True, carries_member_content=floor == "member-words")
    token = set_session_vars(platform="webhook", session_key="webhook-2", turn_event=event)
    try:
        approval_context.set_current_observability_context(turn_id="floor", tool_call_id="call-3")
        if floor == "delegated-child":
            with delegated_child_context("child"):
                result = routine._slack_run("slack_post_message", {**ARGS, "text": "child"})
        else:
            result = routine._slack_run("slack_post_message", {**ARGS, "text": "member"})
    finally:
        clear_session_vars(token)
    assert result.get("sent") is not True and len(slack) == 1


def test_a_fire_with_extra_text_is_not_covered_by_the_routine(slack, bot_home):
    _cron_post(_job(), ARGS, extra_prompt="also be nice")
    assert slack == []
