"""An already authorized Slack send reaches the transport once; everything outside its scope still asks.

Both entry paths run the native slack_post_message against a fake Slack transport: an owner routine in cron (the job
names the destination) and the owner's Bot Chat with a saved always-allow rule.
"""

import logging

import pytest

from tests.tools import test_bot_mode_drafts as drafts
from tests.tools import test_mcp_action_gate as mcp
from tests.tools import test_routine_send as routine
from tools import approval_context, send_rules

bot_home = drafts.bot_home
slack = routine.slack
Owner = mcp.Owner
NAMED_ID, OTHER_ID = routine.NAMED_ID, routine.OTHER_ID
ARGS = {"channel": NAMED_ID, "text": "MRR is up"}


@pytest.fixture(autouse=True)
def _info_logs(caplog):
    caplog.set_level(logging.INFO)


def _bot_chat_post(args, choice="deny"):
    with Owner(choice=choice) as chat:
        approval_context.set_current_observability_context(turn_id=f"turn-{id(args)}", tool_call_id="call-1")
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


def test_a_saved_rule_does_not_cover_an_unattended_routine_that_does_not_name_the_channel(slack, bot_home):
    _bot_chat_post(ARGS, "always")
    sent = len(slack)
    _cron_post(_job(prompt="Post revenue."), ARGS)
    assert len(slack) == sent


def test_a_fire_with_extra_text_is_not_covered_by_the_routine(slack, bot_home):
    _cron_post(_job(), ARGS, extra_prompt="also be nice")
    assert slack == []
