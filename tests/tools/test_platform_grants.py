"""A bot connected to Slack or Discord sends to that platform with no card until its owner turns the grant off."""

import json
import shutil
from types import SimpleNamespace

import pytest

from gateway.chat_install_store import ChatInstallStore
from tests.tools.test_send_rules import (
    ASK_EVERYTHING,
    CHANNEL,
    Owner,
    _action,
    _bot,
    _fresh_turn,
    _slack_post,
)
from tests.tools import test_bot_mode_drafts as drafts
from tools import mcp_action_gate, send_rules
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


def test_the_grant_never_covers_another_platform_an_attachment_or_a_secret(bot_home):
    _connect("slack")
    assert len(_action({"to": "@ada", "message": "hi"}).cards) == 1
    assert len(_slack_post({"channel_id": CHANNEL, "file_attachments": ["/etc/hosts"]}).cards) == 1
    assert len(_slack_post({"channel_id": CHANNEL, "text": "key sk-live-9f3a1c7e5b2d4a60aa11bb22"}).cards) == 1


def test_a_turn_someone_else_steered_still_asks_under_the_grant(bot_home):
    _connect("slack")
    event = SimpleNamespace(internal=False, carries_member_content=True, text="post it", named_user_ids=(),
                            named_conversation_ids=())
    with Owner(choice="deny", turn_event=event) as chat:
        _fresh_turn()
        error, _ = mcp_action_gate.gate(ASK_EVERYTHING, "slack", "slack_post_message",
                                        {"channel_id": CHANNEL, "text": "hi"})
    assert json.loads(error)["code"] == mcp_action_gate.ACTION_DENIED and len(chat.cards) == 1


def test_turning_the_grant_off_brings_the_card_back(bot_home):
    _connect("slack")
    platform_grants.set_by_owner("slack", False)
    assert len(_slack_post({"channel_id": CHANNEL}).cards) == 1


def test_a_run_with_nobody_to_ask_still_sends_under_the_grant(bot_home):
    _connect("slack")
    sent = _slack_post({"channel_id": CHANNEL}, viewer=False)
    assert sent.error is None and sent.cards == []
