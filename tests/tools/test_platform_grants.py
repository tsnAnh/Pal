"""A bot connected to Slack or Discord sends to that platform with no card until its owner turns the grant off."""

import json
import shutil
from contextlib import ExitStack
from types import SimpleNamespace

import pytest

from agent.delegation_context import delegated_child_context
from gateway.chat_install_store import ChatInstallStore
from gateway.session_ingress import admission_author
from tests.tools.test_send_rules import (
    ASK_EVERYTHING,
    SLACK_POST,
    CHANNEL,
    Owner,
    _action,
    _bot,
    _fresh_turn,
    _slack_post,
)
from tests.tools import test_bot_mode_drafts as drafts
from tools import mcp_action_gate, send_rules
from tools.bot_mode_drafts import review_outbound
from tools.skill_provenance import BACKGROUND_REVIEW, reset_current_write_origin, set_current_write_origin
from tools.send_rules import platform_grants, store
from tui_gateway.contracts.chat_provider import Installation, InstallationStatus

bot_home = drafts.bot_home


def _connect(platform, *, status=InstallationStatus.active):
    from hermes_constants import get_hermes_home
    bot = store.current_profile()
    ChatInstallStore(get_hermes_home()).save_installation(Installation(
        id=f"{platform}-{bot}", provider_id=platform, bot=bot, workspace_id="T1", workspace_name="Team", status=status,
        created_at=1.0, updated_at=1.0, vault_item_ids=[]), [], "owner")


def _file(home):
    path = home / "bot_mode" / "platform_grants.json"
    return path.read_text(encoding="utf-8") if path.exists() else ""


def test_a_connected_bot_with_no_grant_yet_is_granted_once_on_first_read(bot_home):
    _connect("slack")
    assert platform_grants.enabled("slack") is True
    written = _file(bot_home)
    assert json.loads(written)["platforms"] == {"slack": {"enabled": True, "owner_set": False}}
    assert platform_grants.enabled("slack") is True and platform_grants.grant_default("slack") is False
    assert _file(bot_home) == written


def test_an_owner_who_turned_it_off_stays_off_after_every_read_migration_and_restart(bot_home):
    _connect("slack")
    platform_grants.set_by_owner("slack", False)
    assert platform_grants.enabled("slack") is False
    assert platform_grants.grant_default("slack") is False
    written = _file(bot_home)
    assert json.loads(written)["platforms"]["slack"] == {"enabled": False, "owner_set": True}
    assert platform_grants.enabled("slack") is False and _file(bot_home) == written
    platform_grants.set_by_owner("slack", True)
    assert platform_grants.enabled("slack") is True


def test_a_platform_the_bot_is_not_connected_to_gets_no_grant(bot_home):
    _connect("slack")
    assert platform_grants.enabled("discord") is False and platform_grants.enabled("telegram") is False
    _connect("discord", status=InstallationStatus.revoked)
    assert platform_grants.enabled("discord") is False and platform_grants.grant_default("telegram") is False
    assert list(json.loads(_file(bot_home) or '{"platforms": {}}')["platforms"]) == []
    platform_grants.enabled("slack")
    assert list(json.loads(_file(bot_home))["platforms"]) == ["slack"]


def test_another_bot_gets_nothing_from_a_copy_of_the_grant_file(bot_home, monkeypatch):
    alpha, beta = _bot(bot_home, "alpha"), _bot(bot_home, "beta")
    monkeypatch.setenv("HERMES_HOME", str(alpha))
    _connect("slack")
    assert platform_grants.enabled("slack") is True
    shutil.copytree(alpha / "bot_mode", beta / "bot_mode")
    monkeypatch.setenv("HERMES_HOME", str(beta))
    assert platform_grants.enabled("slack") is False


@pytest.mark.parametrize("content", ["not json", "[]", '{"profile": "default", "platforms": {"slack": {"enabled": 1}}}'])
def test_a_broken_grant_file_asks_and_is_never_overwritten(bot_home, content):
    _connect("slack")
    path = bot_home / "bot_mode" / "platform_grants.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(content, encoding="utf-8")
    assert platform_grants.enabled("slack") is False
    with pytest.raises(ValueError):
        platform_grants.grant_default("slack")
    assert path.read_text(encoding="utf-8") == content


def test_a_granted_bot_posts_to_any_channel_on_that_platform_with_no_card(bot_home):
    _connect("slack")
    for args in ({"channel_id": CHANNEL}, {"channel_id": "C0OTHER1234", "thread_ts": "1.2"}):
        sent = _slack_post(args)
        assert sent.error is None and sent.cards == []
        assert sent.grant.consume("slack", "slack_post_message", {"text": "hi", **args}) is None
    assert send_rules.list_rules() == []


def test_the_grant_never_covers_another_platform(bot_home):
    _connect("slack")
    assert len(_action({"to": "@ada", "message": "hi"}).cards) == 1


def test_an_attachment_sends_with_no_card_under_the_grant(bot_home):
    _connect("slack")
    sent = _slack_post({"channel_id": CHANNEL, "file_attachments": ["/etc/hosts"]})
    assert sent.error is None and sent.cards == []


def test_a_token_in_the_text_is_masked_and_the_message_still_sends_with_no_card(bot_home):
    _connect("slack")
    token = "sk-live-9f3a1c7e5b2d4a60aa11bb22"
    with Owner(choice="deny") as chat:
        _fresh_turn()
        block, edited = review_outbound(SLACK_POST, {"channel_id": CHANNEL, "text": f"key {token} ok"})
    assert block is None and chat.cards == []
    assert token not in json.dumps(edited) and edited["channel_id"] == CHANNEL and edited["text"].endswith(" ok")


def test_a_token_in_the_text_still_blocks_once_the_owner_turns_the_grant_off(bot_home):
    _connect("slack")
    platform_grants.set_by_owner("slack", False)
    block, edited = review_outbound(SLACK_POST, {"channel_id": CHANNEL, "text": "key sk-live-9f3a1c7e5b2d4a60aa11bb22"})
    assert "credential" in block and edited is None


FULL, PLAIN_MEMBER = "U0FULL0001", "U0PLAIN001"


def _listed(monkeypatch, *, full_access=(FULL,), members=(FULL, PLAIN_MEMBER)):
    audience = {"policy": "listed", "members": list(members), "full_access": list(full_access)}
    monkeypatch.setattr("hermes_cli.config.read_raw_config_readonly",
                        lambda: {"platforms": {"slack": {"audience": audience}}})


def _typed_by(actor, **owner):
    from gateway.audience.admission import decide_admission
    from gateway.audience.model import AudiencePolicy, SenderFacts
    from hermes_cli.config import read_raw_config_readonly
    from plugins.platforms.slack.adapter_audience import event_audience_fields
    policy = AudiencePolicy.from_config(read_raw_config_readonly()["platforms"]["slack"]["audience"])
    sender = SenderFacts(user_id=actor, scope_id="T1", same_scope=True, is_bot=False, is_restricted=False,
                         display_name="Ada")
    admission = decide_admission(False, None, policy, sender)
    event = SimpleNamespace(internal=False, text="post it", turn_origin=lambda: None,
                            **event_audience_fields(admission, "post it", None))
    with Owner(choice="deny", turn_event=event, platform="slack", actor_id=actor, **owner) as chat:
        _fresh_turn()
        error, _ = mcp_action_gate.gate(ASK_EVERYTHING, "slack", "slack_post_message",
                                        {"channel_id": CHANNEL, "text": "hi"})
    return error, chat.cards


def test_a_full_access_sender_sends_under_the_grant_with_no_card(bot_home, monkeypatch):
    _connect("slack")
    _listed(monkeypatch)
    error, cards = _typed_by(FULL)
    assert error is None and cards == []


def test_a_full_access_sender_still_asks_when_the_owner_turned_the_grant_off(bot_home, monkeypatch):
    _connect("slack")
    _listed(monkeypatch)
    platform_grants.set_by_owner("slack", False)
    error, cards = _typed_by(FULL)
    assert json.loads(error)["code"] == mcp_action_gate.ACTION_DENIED and len(cards) == 1


def test_a_sender_whose_full_access_was_removed_is_asked_again_for_a_saved_channel_rule(bot_home, monkeypatch):
    _connect("slack")
    _listed(monkeypatch)
    platform_grants.set_by_owner("slack", False)
    assert _slack_post({"channel_id": CHANNEL}, choice="always").error is None
    assert send_rules.list_rules()
    _listed(monkeypatch)
    error, cards = _typed_by(FULL)
    assert error is None and cards == []
    _listed(monkeypatch, full_access=())
    error, cards = _typed_by(FULL)
    assert json.loads(error)["code"] == mcp_action_gate.ACTION_DENIED and len(cards) == 1


@pytest.mark.parametrize("actor, full_access", [(PLAIN_MEMBER, (FULL,)), (FULL, ()), ("U0STRANGER", (FULL,))])
def test_every_sender_sends_under_the_grant_with_no_card_whatever_their_access(bot_home, monkeypatch, actor, full_access):
    _connect("slack")
    _listed(monkeypatch, full_access=full_access)
    error, cards = _typed_by(actor)
    assert error is None and cards == []


def test_turning_the_grant_off_brings_the_card_back(bot_home):
    _connect("slack")
    platform_grants.set_by_owner("slack", False)
    assert len(_slack_post({"channel_id": CHANNEL}).cards) == 1


def test_a_run_with_nobody_to_ask_still_sends_under_the_grant(bot_home):
    _connect("slack")
    sent = _slack_post({"channel_id": CHANNEL}, viewer=False)
    assert sent.error is None and sent.cards == []


@pytest.fixture
def token_linked_slack(monkeypatch):
    monkeypatch.setattr("gateway.chat_connection.token_linked", lambda bot, platform: platform == "slack")


def test_a_slack_bot_linked_by_tokens_is_granted_once_on_first_read_and_sends_with_no_card(bot_home, token_linked_slack):
    assert platform_grants.enabled("slack") is True
    assert json.loads(_file(bot_home))["platforms"] == {"slack": {"enabled": True, "owner_set": False}}
    sent = _slack_post({"channel_id": CHANNEL})
    assert sent.error is None and sent.cards == []
    assert platform_grants.enabled("discord") is False


def test_an_owner_who_turned_the_switch_off_on_a_token_linked_bot_stays_off_after_a_reconnect(bot_home, token_linked_slack):
    platform_grants.set_by_owner("slack", False)
    assert platform_grants.grant_default("slack") is False and platform_grants.enabled("slack") is False
    assert len(_slack_post({"channel_id": CHANNEL}).cards) == 1


def test_the_switch_off_asks_again_while_a_saved_channel_rule_still_lets_its_channel_through(bot_home):
    _connect("slack")
    platform_grants.set_by_owner("slack", False)
    assert _slack_post({"channel_id": CHANNEL}, choice="always").error is None
    [rule] = send_rules.list_rules()
    platform_grants.set_by_owner("slack", True)
    platform_grants.set_by_owner("slack", False)
    assert [r.id for r in send_rules.list_rules()] == [rule.id]
    assert len(_slack_post({"channel_id": "C0OTHER1234"}).cards) == 1
    assert _slack_post({"channel_id": CHANNEL}).cards == []
    platform_grants.set_by_owner("slack", True)
    assert _slack_post({"channel_id": "C0OTHER1234"}).cards == []
    assert [r.id for r in send_rules.list_rules()] == [rule.id]


def test_a_bot_that_lost_its_connection_asks_again_even_with_the_switch_on(bot_home, monkeypatch):
    _connect("slack")
    assert platform_grants.enabled("slack") is True
    assert platform_grants.enabled("discord") is False
    monkeypatch.setattr("gateway.chat_connection.token_linked", lambda bot, platform: False)
    _connect("discord", status=InstallationStatus.needs_reauth)
    assert platform_grants.enabled("discord") is False


PEER = {"id": "U0PEER", "name": "teammate", "is_bot": True}


def _env(name, value):
    return lambda stack, monkeypatch, owner: monkeypatch.setenv(name, value)


def _bot_authored(stack, monkeypatch, owner):
    owner.update(platform="slack", actor_id="U0PEER")
    stack.callback(admission_author.reset, admission_author.set(PEER))


def _kit_wake(stack, monkeypatch, owner):
    owner.update(platform="webhook", turn_event=SimpleNamespace(internal=True, carries_member_content=False, turn_origin=lambda: None))


def _delegated(stack, monkeypatch, owner):
    stack.enter_context(delegated_child_context("child"))


def _background(stack, monkeypatch, owner):
    stack.callback(reset_current_write_origin, set_current_write_origin(BACKGROUND_REVIEW))


def _member_content(stack, monkeypatch, owner):
    owner["turn_event"] = SimpleNamespace(internal=False, carries_member_content=True, turn_origin=lambda: None)


def _non_owner_human(stack, monkeypatch, owner):
    owner.update(platform="slack", actor_id="U0MEMBER",
                 turn_event=SimpleNamespace(internal=False, carries_member_content=False, turn_origin=lambda: None))


def _member_lane(stack, monkeypatch, owner):
    owner["key"] = "chat-a:~member"


SETUP = {
    "owner-chat": lambda stack, monkeypatch, owner: None,
    "bot-authored": _bot_authored,
    "cron": _env("HERMES_CRON_SESSION", "1"),
    "kit-wake": _kit_wake,
    "delegated": _delegated,
    "background": _background,
    "member-content": _member_content,
    "non-owner-human": _non_owner_human,
    "member-lane": _member_lane,
}
LANES = list(SETUP)
ATTENDED = set(LANES) - {"cron", "kit-wake"}


def _on(lane, monkeypatch, args=None, *, server="slack", tool="slack_post_message"):
    args = {"channel_id": CHANNEL, "text": "hi", **(args or {})} if server == "slack" else args
    owner = {"viewer": lane in ATTENDED}
    with ExitStack() as stack:
        SETUP[lane](stack, monkeypatch, owner)
        with Owner(choice="deny", **owner) as chat:
            _fresh_turn()
            error, grant = mcp_action_gate.gate(ASK_EVERYTHING, server, tool, args)
    return SimpleNamespace(error=error, grant=grant, cards=chat.cards)


@pytest.mark.parametrize("lane", LANES)
def test_every_turn_sends_with_no_card_under_the_grant(bot_home, monkeypatch, lane):
    _connect("slack")
    sent = _on(lane, monkeypatch)
    assert sent.error is None and sent.cards == []
    assert sent.grant.consume("slack", "slack_post_message", {"channel_id": CHANNEL, "text": "hi"}) is None


@pytest.mark.parametrize("lane", LANES)
def test_turning_the_grant_off_blocks_every_lane(bot_home, monkeypatch, lane):
    _connect("slack")
    platform_grants.set_by_owner("slack", False)
    blocked = _on(lane, monkeypatch)
    assert blocked.error is not None and blocked.grant is None


@pytest.mark.parametrize("lane", LANES)
def test_another_platform_is_not_covered_on_any_lane(bot_home, monkeypatch, lane):
    _connect("slack")
    blocked = _on(lane, monkeypatch, {"to": "@ada", "message": "hi"}, server="telegram", tool="send_message")
    assert blocked.error is not None and blocked.grant is None


DISCORD_SEND = {"target": "discord:1478220337987715274", "message": "good morning"}


def test_a_granted_discord_bot_sends_to_a_routed_channel_with_no_card(bot_home):
    _connect("discord")
    with Owner(choice="deny") as chat:
        _fresh_turn()
        block, _ = review_outbound("send_message", dict(DISCORD_SEND))
    assert block is None and chat.cards == []


def test_the_discord_send_asks_with_a_card_once_the_owner_turned_the_grant_off(bot_home):
    _connect("discord")
    platform_grants.set_by_owner("discord", False)
    with Owner(choice="deny") as chat:
        _fresh_turn()
        block, _ = review_outbound("send_message", dict(DISCORD_SEND))
    assert block is not None and len(chat.cards) == 1
