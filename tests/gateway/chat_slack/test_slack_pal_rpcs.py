"""What Pal drives for a Slack bot that talks to more than its owner: install defaults, who may talk, where reports
go, leaving a channel, the bot's picture and its automatic identity push, and the owner desk. The real RPCs, service
and Slack provider run over the fake Slack transport.
"""

from __future__ import annotations

import base64
import io
import time

import pytest

from PIL import Image

from gateway import chat_identity_sync
from gateway.audience import AudiencePolicy
from gateway.chat_audience import read_audience
from gateway.chat_install_store import ChatInstallStore
from tui_gateway.contracts.chat_provider import Installation, InstallationStatus
from gateway.chat_slack.provider import profile_identity
from gateway.desk.model import ItemState, Origin, Recipient
from gateway.desk.owner import OwnerContact
from gateway.desk.service import Desk
from gateway.desk.store import DeskStore
from hermes_cli.config import read_config_doc, save_env_value
from hermes_cli.profiles import get_profile_dir
from hermes_cli.web_routers import messaging
from tests.gateway.chat_slack.fake_slack import BOT_TOKEN, FakeSlack
from tests.gateway.chat_slack.test_slack_install_profiles import BOT, TEAM, Rig
from tests.tui_gateway.contracts.chat_provider_fakes import FIXED_NOW
from tests.waiting import wait_until
from tools.send_rules import platform_grants
from tui_gateway import server
from tui_gateway.desk_feed import DeskFeed
from utils.files import atomic_yaml_write

OWNER = "UOWNER"


@pytest.fixture
def rig(tmp_path, monkeypatch):
    return lambda **options: Rig(tmp_path, monkeypatch, FakeSlack(now=FIXED_NOW, **options))


def _config(profile: str) -> dict:
    path = get_profile_dir(profile) / "config.yaml"
    return dict(read_config_doc(path) or {}) if path.exists() else {}


def _png_url(side: int = 512) -> str:
    out = io.BytesIO()
    Image.new("RGB", (side, side), (20, 120, 220)).save(out, format="PNG")
    return "data:image/png;base64," + base64.b64encode(out.getvalue()).decode()


def _reason(response: dict) -> str:
    return response["error"]["data"]["reason"]


def _desk_rpc(method: str, **params) -> dict:
    return server.handle_request({"id": "1", "method": method, "params": {"profile": BOT, **params}})


def _next_changes(feed: DeskFeed, home) -> list:
    found: list = []
    wait_until(lambda: found.extend(feed.changes([home])) or found, what="a desk change")
    return found


def _wait_idle(bot: str = BOT) -> None:
    deadline = time.time() + 15
    while bot in chat_identity_sync._running and time.time() < deadline:
        time.sleep(0.05)
    assert bot not in chat_identity_sync._running


def _desk_ask(r, conversation: str = "C1") -> str:
    desk = Desk(get_profile_dir(BOT), profile=BOT)
    reservation = desk.begin_ask(
        item_id="dk_test_ask", origin=Origin("agent:main:slack:dm:1", BOT), contact=OwnerContact("slack", TEAM, OWNER, None),
        target=Recipient("slack", TEAM, "U0AMY0001", conversation, None, False), question="Which room?", wait_minutes=60)
    desk.open_ask(reservation.item, "1.0")
    return reservation.item.id


def test_new_install_follows_its_threads_opens_to_the_workspace_and_reports_to_the_owner_dm(rig):
    r = rig()
    r.install()
    config = _config(BOT)
    assert config["platforms"]["slack"]["audience"]["policy"] == "workspace"
    assert config["platforms"]["slack"]["home_channel"] == {
        "platform": "slack", "chat_id": f"D{OWNER}", "name": "Direct messages", "user_id": OWNER, "scope_id": TEAM}
    assert config["slack"] == {"thread_followup_silence": True}
    assert "audience" not in _config("default").get("platforms", {}).get("slack", {})


def test_install_defaults_keep_what_the_owner_already_chose(rig):
    r = rig()
    path = get_profile_dir(BOT) / "config.yaml"
    atomic_yaml_write(path, {"platforms": {"slack": {"audience": {"policy": "listed", "members": ["U0AMY0001"]}}},
                             "slack": {"thread_followup_silence": False}})
    r.install()
    config = _config(BOT)
    assert config["platforms"]["slack"]["audience"] == {"policy": "listed", "members": ["U0AMY0001"]}
    assert config["slack"]["thread_followup_silence"] is False
    assert config["platforms"]["slack"]["home_channel"]["chat_id"] == f"D{OWNER}"


def test_audience_changes_are_compare_and_set_and_live(rig):
    r = rig()
    r.install()
    first = r.rpc("chat.audience.get")["result"]
    assert (first["policy"], first["revision"], first["members"]) == ("workspace", 0, [])
    changed = r.rpc("chat.audience.set", policy="listed", members=["U0AMY0001"], include_restricted=True,
                    member_turns_per_hour=5, expected_revision=0)["result"]
    assert changed["revision"] == 1 and changed["members"] == [{"id": "U0AMY0001", "name": "Amy Adams"}]
    with messaging._profile_scope(BOT):
        live = read_audience("slack")
    assert live.policy == AudiencePolicy.from_config(
        {"policy": "listed", "members": ["U0AMY0001"], "include_restricted": True, "member_turns_per_hour": 5})
    assert _reason(r.rpc("chat.audience.set", policy="owner_only", expected_revision=0)) == "stale_revision"
    assert _reason(r.rpc("chat.audience.set", policy="listed", members=["not a member"], expected_revision=1)) == "invalid_input"
    back = r.rpc("chat.audience.set", policy="workspace", expected_revision=1)["result"]
    assert back["members"] == [{"id": "U0AMY0001", "name": "Amy Adams"}] and back["revision"] == 2


def test_full_access_survives_policy_changes_and_follows_the_member_list(rig):
    r = rig()
    r.install()
    amy, bob = "U0AMY0001", "U0BOB0001"
    assert r.rpc("chat.audience.get")["result"]["full_access"] == []
    assert _reason(r.rpc("chat.audience.set", policy="listed", members=[amy], full_access=["no"],
                         expected_revision=0)) == "invalid_input"
    set_full = r.rpc("chat.audience.set", policy="listed", members=[amy, bob], full_access=[bob, amy],
                     expected_revision=0)["result"]
    assert set_full["full_access"] == sorted([amy, bob])
    tuned = r.rpc("chat.audience.set", policy="listed", include_restricted=True, member_turns_per_hour=9,
                  expected_revision=1)["result"]
    assert tuned["full_access"] == sorted([amy, bob])
    wider = r.rpc("chat.audience.set", policy="workspace", expected_revision=2)["result"]
    assert wider["full_access"] == sorted([amy, bob])
    pruned = r.rpc("chat.audience.set", policy="listed", members=[amy], expected_revision=3)["result"]
    assert pruned["full_access"] == [amy]
    with messaging._profile_scope(BOT):
        assert read_audience("slack").policy.full_access == frozenset({amy})
    cleared = r.rpc("chat.audience.set", policy="listed", full_access=[], expected_revision=4)["result"]
    assert cleared["full_access"] == [] and cleared["members"] == [{"id": amy, "name": "Amy Adams"}]


def test_full_access_not_in_the_listed_members_is_dropped(rig):
    r = rig()
    r.install()
    result = r.rpc("chat.audience.set", policy="listed", members=["U0AMY0001"], full_access=["U0BOB0001"],
                   expected_revision=0)["result"]
    assert result["full_access"] == []


def test_a_token_linked_bot_keeps_full_access_through_a_policy_change(rig, monkeypatch):
    r = rig()
    _link_by_tokens(monkeypatch)
    first = r.rpc("chat.audience.set", workspace="", policy="listed", members=["U0AMY0001"], full_access=["U0AMY0001"],
                  expected_revision=0)["result"]
    assert first["full_access"] == ["U0AMY0001"]
    again = r.rpc("chat.audience.set", workspace="", policy="listed", member_turns_per_hour=3, expected_revision=1)["result"]
    assert again["full_access"] == ["U0AMY0001"]


def test_people_list_has_only_humans_of_the_workspace_and_filters_by_name(rig):
    r = rig()
    r.install()
    everyone = r.rpc("chat.people.list")["result"]
    assert [p["id"] for p in everyone["people"]] == [OWNER, "U0AMY0001", "U0GUEST01"]
    assert everyone["next_cursor"] is None
    assert [p["is_restricted"] for p in everyone["people"]] == [False, False, True]
    assert [p["id"] for p in r.rpc("chat.people.list", query="AMY")["result"]["people"]] == ["U0AMY0001"]


def test_report_destination_is_the_owner_dm_or_a_joined_channel_and_keeps_the_owner_contact(rig):
    r = rig()
    r.install()
    assert r.rpc("chat.report.get")["result"]["destination"] == {"kind": "owner_dm", "space_id": None, "name": ""}
    assert _reason(r.rpc("chat.report.set", destination={"kind": "space", "space_id": "C1"})) == "not_joined"
    moved = r.rpc("chat.report.set", destination={"kind": "space", "space_id": "G1"})["result"]["destination"]
    assert moved == {"kind": "space", "space_id": "G1", "name": "secret-plans"}
    home = _config(BOT)["platforms"]["slack"]["home_channel"]
    assert (home["chat_id"], home["user_id"], home["scope_id"]) == ("G1", OWNER, TEAM)
    assert r.rpc("chat.report.set", destination={"kind": "owner_dm"})["result"]["destination"]["kind"] == "owner_dm"
    assert _config(BOT)["platforms"]["slack"]["home_channel"]["chat_id"] == f"D{OWNER}"


def test_leaving_a_channel_drops_its_binding_retires_its_questions_and_can_repeat(rig):
    r = rig()
    r.install()
    assert r.rpc("chat.space.join", space_id="C1", hello=False)["result"]["outcome"] == "joined"
    ask = _desk_ask(r)
    assert [b["space_id"] for b in r.rpc("chat.binding.list")["result"]["bindings"]] == ["C1"]
    assert r.rpc("chat.space.leave", space_id="C1")["result"] == {"outcome": "left"}
    assert r.rpc("chat.binding.list")["result"]["bindings"] == []
    assert DeskStore(get_profile_dir(BOT)).get(ask).state.value == "expired"
    assert r.rpc("chat.space.leave", space_id="C1")["result"] == {"outcome": "not_member"}


def test_a_workspace_never_probed_is_probed_once_and_the_pushed_picture_becomes_the_app_icon(rig):
    r = rig()
    r.install()
    with r.workspace_records().edit() as data:
        kept = {k: v for k, v in data["workspaces"]["w1"].items() if k != "probed_at"}
        data["workspaces"]["w1"] = {**kept, "capabilities": {"unattended_refresh": "automatic"}}
    r.slack.calls.clear()
    assert r.rpc("chat.install.set_icon", data=_png_url())["result"] == {"ok": True}
    _wait_idle()
    assert "apps.icon.set" in r.slack.calls
    probed = r.workspace_records().workspace("w1")
    assert probed["capabilities"]["set_icon"] == "automatic" and probed.get("probed_at")
    r.slack.calls.clear()
    assert r.rpc("chat.install.set_icon", data=_png_url())["result"] == {"ok": True}
    _wait_idle()
    assert "apps.icon.set" in r.slack.calls and "apps.manifest.create" not in r.slack.calls


def test_the_bots_own_picture_is_stored_per_bot_and_pushed_to_slack(rig):
    r = rig()
    r.install()
    assert _reason(r.rpc("chat.install.set_icon", data="data:image/png;base64,AAAA")) == "invalid_image"
    assert _reason(r.rpc("chat.install.set_icon", data=_png_url(64))) == "invalid_image"
    r.slack.calls.clear()
    assert r.rpc("chat.install.set_icon", data=_png_url())["result"] == {"ok": True}
    icon = get_profile_dir(BOT) / "chat_slack" / "icon.png"
    assert icon.is_file() and not (get_profile_dir("default") / "chat_slack" / "icon.png").exists()
    _wait_idle()
    assert "apps.icon.set" in r.slack.calls and "apps.manifest.update" in r.slack.calls
    assert ChatInstallStore(r.home).pending_identity(BOT) == []
    with messaging._profile_scope(BOT):
        assert profile_identity(BOT).avatar_path == str(icon)
        photo = get_profile_dir(BOT) / "assets" / "avatar.png"
        photo.parent.mkdir(parents=True, exist_ok=True)
        photo.write_bytes(icon.read_bytes())
        assert profile_identity(BOT).avatar_path == str(photo)


def test_a_failed_identity_push_stays_pending_and_the_next_connect_finishes_it(rig):
    r = rig()
    r.install()
    store = ChatInstallStore(r.home)
    r.slack.fail["apps.manifest.update"] = "network"
    chat_identity_sync.schedule_identity_sync(BOT, r.home)
    _wait_idle()
    assert len(store.pending_identity(BOT)) == 1
    del r.slack.fail["apps.manifest.update"]
    chat_identity_sync.retry_pending_identity(BOT, r.home)
    _wait_idle()
    assert store.pending_identity(BOT) == []


def test_desk_items_list_and_decide_with_the_revision_the_owner_saw(rig):
    r = rig()
    r.install()
    desk = Desk(get_profile_dir(BOT), profile=BOT)
    item = desk.request_send(
        item_id="dk_test_send", origin=Origin("agent:main:slack:dm:1", BOT), contact=OwnerContact("slack", TEAM, OWNER, None),
        to=Recipient("slack", TEAM, "U0AMY0001", None, None, True), text="Lunch is at noon", label="Amy Adams",
        wait_for_reply=False, wait_minutes=None)
    listed = _desk_rpc("chat.desk.list")["result"]["items"]
    assert [(i["id"], i["state"], i["text"], i["where"]["label"]) for i in listed] == [
        ("dk_test_send", "open", "Lunch is at noon", "Amy Adams")]
    stale = _desk_rpc("chat.desk.decide", item_id=item.id, choice="decline", expected_revision=item.revision + 1)
    assert _reason(stale) == "stale_revision" and stale["error"]["data"]["item"]["state"] == "open"
    decided = _desk_rpc("chat.desk.decide", item_id=item.id, choice="decline", expected_revision=item.revision)
    assert decided["result"]["item"]["state"] == "declined"
    assert _reason(_desk_rpc("chat.desk.decide", item_id="missing", choice="approve", expected_revision=0)) == "not_found"
    assert _desk_rpc("chat.desk.list")["result"]["items"] == []


def test_the_desk_feed_reports_each_new_revision_once(tmp_path):
    feed = DeskFeed()
    desk = Desk(tmp_path, profile="p")
    assert feed.changes([tmp_path]) == []
    item = desk.request_send(
        item_id="dk_feed", origin=Origin("k", "p"), contact=OwnerContact("slack", TEAM, OWNER, None),
        to=Recipient("slack", TEAM, "U0AMY0001", None, None, True), text="hi", label="Amy", wait_for_reply=False, wait_minutes=None)
    assert [(i.id, i.revision) for _, i in _next_changes(feed, tmp_path)] == [("dk_feed", 0)]
    assert feed.changes([tmp_path]) == []
    desk.store.transition(item.id, item.state, ItemState.DECLINED, revision=item.revision)
    assert [(i.id, i.revision) for _, i in _next_changes(feed, tmp_path)] == [("dk_feed", 1)]


def _link_by_tokens(monkeypatch, state: str = "connected") -> None:
    with messaging._profile_scope(BOT):
        save_env_value("SLACK_BOT_TOKEN", BOT_TOKEN)
    monkeypatch.setattr(messaging, "_platform_payloads", lambda _dir, _entries: [{"configured": True, "state": state}])


def _save_installation(r, platform: str, status=InstallationStatus.active) -> None:
    ChatInstallStore(r.home).save_installation(Installation(
        id=f"{platform}-{BOT}", provider_id=platform, bot=BOT, workspace_id=f"W-{platform}", workspace_name=f"{platform} team",
        status=status, created_at=1.0, updated_at=1.0, vault_item_ids=[]), [], OWNER)


def _grant(platform: str) -> bool:
    with messaging._profile_scope(BOT):
        return platform_grants.enabled(platform)


def _raw(method: str, **params) -> dict:
    return server.handle_request({"id": "1", "method": method, "params": {"profile": BOT, **params}})


def _connections(r) -> dict:
    response = _raw("chat.connection.status")
    assert "error" not in response, response["error"]
    from tui_gateway.contracts import METHODS
    METHODS["chat.connection.status"].result.model_validate(response["result"])
    assert [row["provider_id"] for row in response["result"]["connections"]] == ["slack", "discord"]
    return {row["provider_id"]: row for row in response["result"]["connections"]}


def test_a_bot_with_no_connection_reads_not_connected_with_no_grant_and_cannot_set_one(rig):
    r = rig()
    for row in _connections(r).values():
        assert row == {"provider_id": row["provider_id"], "connected": False, "needs_reauth": False, "workspace_id": None,
                       "workspace_name": None, "send_grant": False}
    assert _reason(_raw("chat.send_grant.set", provider_id="slack", enabled=True)) == "no_installation"
    assert _reason(_raw("chat.send_grant.set", provider_id="discord", enabled=True)) == "no_installation"
    assert _reason(_raw("chat.send_grant.set", provider_id="telegram", enabled=True)) == "invalid_input"
    assert _grant("slack") is False


def test_an_installed_bot_shows_its_workspace_and_is_granted_on_first_connect(rig):
    r = rig()
    r.install()
    slack = _connections(r)["slack"]
    assert (slack["connected"], slack["workspace_id"], slack["workspace_name"], slack["send_grant"]) == (True, TEAM, "Acme", True)
    assert _connections(r)["discord"]["connected"] is False


def test_a_discord_installation_shows_its_server_and_takes_its_own_switch(rig):
    r = rig()
    _save_installation(r, "discord")
    discord = _connections(r)["discord"]
    assert (discord["connected"], discord["workspace_name"], discord["send_grant"]) == (True, "discord team", True)
    assert _raw("chat.send_grant.set", provider_id="discord", enabled=False)["result"] == {"provider_id": "discord", "enabled": False}
    after = _connections(r)
    assert after["discord"]["send_grant"] is False and after["slack"]["send_grant"] is False


def test_an_installation_that_needs_the_owner_again_reads_needs_reauth_and_not_connected(rig):
    r = rig()
    _save_installation(r, "slack", InstallationStatus.needs_reauth)
    slack = _connections(r)["slack"]
    assert (slack["connected"], slack["needs_reauth"], slack["workspace_name"], slack["send_grant"]) == (False, True, "slack team", False)
    assert _reason(_raw("chat.send_grant.set", provider_id="slack", enabled=True)) == "no_installation"


def test_a_revoked_installation_reads_not_connected(rig):
    r = rig()
    _save_installation(r, "slack", InstallationStatus.revoked)
    assert _connections(r)["slack"]["connected"] is False and _connections(r)["slack"]["needs_reauth"] is False


@pytest.mark.parametrize("state, connected", [("connected", True), ("starting", True), ("startup_failed", False), ("gateway_stopped", False)])
def test_a_slack_bot_linked_by_tokens_is_connected_with_no_workspace_and_granted_by_default(rig, monkeypatch, state, connected):
    r = rig()
    _link_by_tokens(monkeypatch, state)
    slack = _connections(r)["slack"]
    assert slack == {"provider_id": "slack", "connected": connected, "needs_reauth": False, "workspace_id": None,
                     "workspace_name": None, "send_grant": connected}
    assert _connections(r)["discord"]["connected"] is False


def test_a_slack_bot_with_tokens_missing_is_not_connected(rig, monkeypatch):
    r = rig()
    monkeypatch.setattr(messaging, "_platform_payloads", lambda _dir, _entries: [{"configured": False, "state": "not_configured"}])
    assert _connections(r)["slack"]["connected"] is False


def test_the_switch_writes_the_grant_the_send_gate_reads_and_turning_it_off_keeps_the_owner_choice(rig, monkeypatch):
    r = rig()
    _link_by_tokens(monkeypatch)
    assert _raw("chat.send_grant.set", provider_id="slack", enabled=False)["result"] == {"provider_id": "slack", "enabled": False}
    assert _grant("slack") is False and _connections(r)["slack"]["send_grant"] is False
    with messaging._profile_scope(BOT):
        assert platform_grants.grant_default("slack") is False
    assert _grant("slack") is False
    assert _raw("chat.send_grant.set", provider_id="slack", enabled=True)["result"]["enabled"] is True
    assert _grant("slack") is True and _connections(r)["slack"]["send_grant"] is True


def test_the_switch_of_one_bot_leaves_another_bot_alone(rig, monkeypatch):
    r = rig()
    _link_by_tokens(monkeypatch)
    with r.acting_as("other"):
        _save_installation(r, "slack")
    _raw("chat.send_grant.set", provider_id="slack", enabled=False)
    with messaging._profile_scope("other"):
        assert platform_grants.enabled("slack") is True


def test_a_token_linked_connect_grants_the_platform_and_a_failed_grant_does_not_fail_the_connect(rig, monkeypatch):
    rig()
    monkeypatch.setattr(messaging, "_notify_multiplexer_hot_serve", lambda *_: True)
    app_token = "xapp-1-A0ABCDEFGH-3333333333-SecretValue"
    real = messaging._platform_payloads
    monkeypatch.setattr(messaging, "_platform_payloads", lambda d, e: [{**real(d, e)[0], "configured": True, "state": "connected"}])
    connected = server.handle_request({"id": "1", "method": "messaging.slack.connect", "params": {
        "profile": BOT, "bot_token": BOT_TOKEN, "app_token": app_token}})
    assert "error" not in connected, connected["error"]
    with messaging._profile_scope(BOT):
        assert (platform_grants.grants_path().exists(), platform_grants.enabled("slack")) == (True, True)

    def explode(_platform):
        raise OSError("disk says no")
    monkeypatch.setattr(platform_grants, "grant_default", explode)
    again = server.handle_request({"id": "1", "method": "messaging.slack.connect", "params": {
        "profile": BOT, "bot_token": BOT_TOKEN, "app_token": app_token}})
    assert "error" not in again and "disk says no" not in json_text(again)


def json_text(value) -> str:
    import json
    return json.dumps(value)


def test_a_token_linked_bot_reads_and_changes_its_audience_and_lists_people_with_no_installation(rig, monkeypatch):
    r = rig()
    _link_by_tokens(monkeypatch)
    first = r.rpc("chat.audience.get", workspace="")["result"]
    assert (first["policy"], first["revision"], first["members"]) == ("owner_only", 0, [])
    changed = r.rpc("chat.audience.set", workspace="", policy="listed", members=["U0AMY0001"], include_restricted=True,
                    member_turns_per_hour=5, expected_revision=0)["result"]
    assert changed["revision"] == 1 and changed["members"] == [{"id": "U0AMY0001", "name": "Amy Adams"}]
    with messaging._profile_scope(BOT):
        live = read_audience("slack")
    assert live.policy == AudiencePolicy.from_config(
        {"policy": "listed", "members": ["U0AMY0001"], "include_restricted": True, "member_turns_per_hour": 5})
    assert _reason(r.rpc("chat.audience.set", workspace="", policy="owner_only", expected_revision=0)) == "stale_revision"
    assert _reason(r.rpc("chat.audience.set", workspace="", policy="listed", members=["no"], expected_revision=1)) == "invalid_input"
    people = r.rpc("chat.people.list", workspace="")["result"]
    assert [p["id"] for p in people["people"]] == [OWNER, "U0AMY0001", "U0GUEST01"]
    assert [p["id"] for p in r.rpc("chat.people.list", workspace="", query="amy")["result"]["people"]] == ["U0AMY0001"]
    assert _reason(r.rpc("chat.audience.names", workspace="")) == "not_implemented"
    assert BOT_TOKEN not in json_text([first, changed, people])


def test_audience_and_people_still_need_a_connection(rig):
    r = rig()
    for method in ("chat.audience.get", "chat.audience.names", "chat.people.list"):
        assert _reason(r.rpc(method, workspace="")) == "no_installation"
    assert _reason(r.rpc("chat.audience.set", workspace="", policy="owner_only", expected_revision=0)) == "no_installation"


def test_a_slack_failure_on_the_people_list_of_a_token_linked_bot_leaks_no_token(rig, monkeypatch):
    r = rig()
    _link_by_tokens(monkeypatch)
    r.slack.fail["users.list"] = "network"
    response = r.rpc("chat.people.list", workspace="")
    assert _reason(response) == "provider_failed" and BOT_TOKEN not in json_text(response)
