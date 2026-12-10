from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import discord
import pytest

from gateway.channel_settings.resolver import store_for
from gateway.channel_settings.types import LEGACY_SPACE, Channel, Defaults, Mode
from gateway.platforms.helpers import MessageDeduplicator
from gateway.chat_discord.default_profile import GATE_ENV_KEYS, default_profile_scope
from hermes_cli.config import load_env
from hermes_cli.profiles import create_profile
from plugins.platforms.discord.adapter import DiscordAdapter
from tests.gateway.chat_discord.discord_kit import BOT, Kit
from tests.gateway.chat_discord.fake_discord import GUILD_ID, OWNER_ID
from tui_gateway import chat_providers, server
from tui_gateway.ws_legacy_fallback import _connection_profile_home

STRANGER = "223456789012345678"
FRIEND = "323456789012345678"
ROLE = "423456789012345678"
CHANNEL = "523456789012345678"
BOT_USER_ID = 99
SECRET_TEXT = "please run the deploy script with my password hunter2"
DAY = 24 * 3600.0


class Server:
    def __init__(self, kit: Kit, monkeypatch):
        self.kit = kit
        monkeypatch.setattr(server, "_hermes_home", kit.home)
        monkeypatch.setattr("gateway.chat_install_runtime.build_service", lambda _home: kit.service())
        monkeypatch.setattr(chat_providers, "PROVIDER_FACTORIES", {"discord": lambda **_: kit.provider})
        create_profile(BOT, no_alias=True, no_skills=True)
        create_profile("other", no_alias=True, no_skills=True)
        kit.provider.allowlist.scope = kit.provider.access._scope = default_profile_scope
        kit.allow_owner()
        kit.service().begin(BOT, "discord", GUILD_ID)
        kit.provider.records.update_app(BOT, GUILD_ID, owner_id=OWNER_ID)

    def rpc(self, method: str, profile: str = BOT, **params) -> dict:
        return server.handle_request({"id": "1", "method": method, "params": {
            "profile": profile, "provider_id": "discord", "workspace": GUILD_ID, **params}})

    def get(self) -> dict:
        response = self.rpc("chat.audience.get")
        assert "error" not in response, response["error"]
        return response["result"]

    def set(self, **params) -> dict:
        return self.rpc("chat.audience.set", policy=params.pop("policy", "listed"), **params)


class Gate:
    def __init__(self, kit: Kit, monkeypatch):
        adapter = object.__new__(DiscordAdapter)
        adapter.platform = SimpleNamespace(value="discord")
        adapter.config = SimpleNamespace(extra={})
        adapter._client = SimpleNamespace(user=SimpleNamespace(id=BOT_USER_ID, bot=True), get_guild=lambda _id: None)
        adapter._dedup = MessageDeduplicator()
        adapter._pending_access = kit.pending
        adapter._username_to_id = {}
        adapter._username_resolved_ids = set()
        adapter._derive_connect_gates()
        self.adapter, self.kit, self.monkeypatch = adapter, kit, monkeypatch
        self.next_id, self.rebuilt_at = 1000, 0

    def rebuild_when_reloaded(self) -> None:
        if self.kit.runtime.reloads == self.rebuilt_at:
            return
        self.rebuilt_at = self.kit.runtime.reloads
        env = load_env()
        for key in GATE_ENV_KEYS:
            self.monkeypatch.setenv(key, env[key]) if env.get(key) else self.monkeypatch.delenv(key, raising=False)
        self.adapter._derive_connect_gates()

    def message(self, user_id: str, *, name: str = "Sam", text: str = SECRET_TEXT, guild=None, channel_id: int = 777,
                roles=()):
        self.next_id += 1
        channel = SimpleNamespace(id=channel_id)
        author = SimpleNamespace(id=int(user_id), bot=False, display_name=name, name=name.lower(), roles=list(roles),
                                 guild=guild)
        return SimpleNamespace(
            id=self.next_id, author=author, channel=channel, content=text, mentions=[], guild=guild, webhook_id=None,
            type=discord.MessageType.default, reference=None, flags=SimpleNamespace(value=0))

    def admitted(self, message) -> bool:
        self.rebuild_when_reloaded()
        return self.adapter._discord_message_admission(message, claim=True)[0]


@pytest.fixture
def rig(tmp_path, monkeypatch):
    kit = Kit(tmp_path, monkeypatch)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    return Server(kit, monkeypatch), Gate(kit, monkeypatch), kit


def env_file(key: str) -> str | None:
    return load_env().get(key)


def reason(response: dict) -> str:
    return response["error"]["data"]["reason"]


def test_a_fresh_bot_is_owner_only_and_reports_the_live_adapter(rig):
    api, _, _ = rig
    got = api.get()
    assert got["policy"] == "owner_only" and got["revision"] == 0
    assert got["members"] == [{"id": OWNER_ID, "name": ""}]
    assert (got["role_ids"], got["channel_ids"], got["require_mention"], got["pending"]) == ([], [], True, [])
    assert got["adapter"] == {"state": "online", "reason": None}


def test_a_stranger_is_ignored_silently_and_listed_once_without_their_text(rig):
    api, gate, kit = rig
    assert gate.admitted(gate.message(OWNER_ID)) is True
    first = gate.message(STRANGER, name="Sam", channel_id=777)
    assert gate.admitted(first) is False
    assert gate.admitted(gate.message(STRANGER, name="Sam again")) is False
    [entry] = api.get()["pending"]
    assert entry == {"user_id": STRANGER, "display_name": "Sam", "first_seen_at": kit.now, "channel_id": "777"}
    assert SECRET_TEXT not in kit.pending.path.read_text(encoding="utf-8")


def test_approving_adds_the_id_and_the_next_message_is_accepted(rig):
    api, gate, _ = rig
    assert gate.admitted(gate.message(STRANGER)) is False
    approved = api.rpc("chat.audience.approve", user_id=STRANGER, expected_revision=0)["result"]
    assert approved["revision"] == 1 and approved["pending"] == []
    assert [m["id"] for m in approved["members"]] == [OWNER_ID, STRANGER] and approved["policy"] == "listed"
    assert env_file("DISCORD_ALLOWED_USERS") == f"{OWNER_ID},{STRANGER}"
    assert gate.admitted(gate.message(STRANGER)) is True


def test_dismissing_drops_the_entry_and_quiets_the_user_for_24_hours(rig):
    api, gate, kit = rig
    gate.admitted(gate.message(STRANGER))
    assert api.rpc("chat.audience.dismiss", user_id=STRANGER)["result"]["pending"] == []
    kit.now += DAY - 60
    assert gate.admitted(gate.message(STRANGER)) is False
    assert api.get()["pending"] == []
    kit.now += 120
    gate.admitted(gate.message(STRANGER))
    assert [p["user_id"] for p in api.get()["pending"]] == [STRANGER]


def test_the_pending_list_holds_20_entries_and_ignores_the_rest(rig):
    api, gate, _ = rig
    for offset in range(25):
        gate.admitted(gate.message(str(600000000000000000 + offset)))
    assert len(api.get()["pending"]) == 20


def test_approve_and_dismiss_of_a_user_that_is_not_pending_say_so(rig):
    api, _, _ = rig
    assert reason(api.rpc("chat.audience.approve", user_id=STRANGER, expected_revision=0)) == "not_found"
    assert reason(api.rpc("chat.audience.dismiss", user_id=STRANGER)) == "not_found"
    assert env_file("DISCORD_ALLOWED_USERS") == OWNER_ID


def test_a_write_sets_users_roles_channels_and_mention_together_and_applies_without_restart(rig):
    api, gate, kit = rig
    reloads = kit.runtime.reloads
    done = api.set(members=[FRIEND], role_ids=[ROLE], channel_ids=[CHANNEL], require_mention=False,
                   expected_revision=0)["result"]
    assert done["revision"] == 1 and done["policy"] == "listed"
    assert [m["id"] for m in done["members"]] == [OWNER_ID, FRIEND]
    assert (done["role_ids"], done["channel_ids"], done["require_mention"]) == ([ROLE], [CHANNEL], False)
    assert kit.runtime.reloads == reloads + 1 and kit.restarts == []
    assert gate.admitted(gate.message(FRIEND)) is True
    assert api.get() == done
    records = store_for().records()
    assert records[Defaults("discord")].enabled is False and records[Defaults("discord")].mode is Mode.FREE
    assert records[Channel("discord", LEGACY_SPACE, CHANNEL)].enabled is True


def test_clearing_the_channel_list_enables_every_channel_again(rig):
    api, _, _ = rig
    api.set(channel_ids=[CHANNEL], expected_revision=0)
    done = api.set(channel_ids=[], expected_revision=1)["result"]
    assert done["channel_ids"] == [] and done["require_mention"] is True
    records = store_for().records()
    assert Defaults("discord") not in records or records[Defaults("discord")].enabled is None
    assert records.get(Channel("discord", LEGACY_SPACE, CHANNEL)) is None or records[Channel("discord", LEGACY_SPACE, CHANNEL)].enabled is None


def test_channels_enabled_in_the_app_show_up_as_the_allowed_channels(rig):
    api, _, _ = rig
    store_for().update(Defaults("discord"), {"enabled": False})
    store_for().update(Channel("discord", GUILD_ID, CHANNEL), {"enabled": True})
    assert api.get()["channel_ids"] == [CHANNEL]


def test_the_owner_cannot_be_removed(rig):
    api, _, _ = rig
    done = api.set(members=[FRIEND], expected_revision=0)["result"]
    assert [m["id"] for m in done["members"]] == [OWNER_ID, FRIEND]
    reset = api.set(policy="owner_only", expected_revision=1)["result"]
    assert [m["id"] for m in reset["members"]] == [OWNER_ID] and reset["policy"] == "owner_only"


def test_a_user_with_an_allowed_role_is_admitted_in_the_guild(rig):
    api, gate, _ = rig
    api.set(role_ids=[ROLE], expected_revision=0)
    member = SimpleNamespace(id=int(STRANGER), roles=[SimpleNamespace(id=int(ROLE))])
    guild = SimpleNamespace(id=int(GUILD_ID), get_member=lambda uid: member if uid == member.id else None)
    assert gate.admitted(gate.message(STRANGER, guild=guild, roles=member.roles)) is True
    assert gate.admitted(gate.message(FRIEND, guild=guild)) is False


@pytest.mark.parametrize("params", [
    {"members": ["not-an-id"]}, {"members": ["<@123>x"]}, {"role_ids": ["12 3"]}, {"channel_ids": ["*"]},
    {"members": ["1" * 21]}, {"role_ids": [""]},
])
def test_an_invalid_id_is_refused_and_the_old_allowlist_stays(rig, params):
    api, gate, _ = rig
    before = api.get()
    assert reason(api.set(expected_revision=0, **params)) == "invalid_input"
    assert api.get() == before and env_file("DISCORD_ALLOWED_USERS") == OWNER_ID
    assert gate.admitted(gate.message(OWNER_ID)) is True


def test_everyone_is_not_a_discord_policy(rig):
    api, _, _ = rig
    assert reason(api.set(policy="workspace", expected_revision=0)) == "invalid_input"
    assert api.get()["revision"] == 0


def test_a_stale_revision_is_refused_and_changes_nothing(rig):
    api, _, _ = rig
    api.set(members=[FRIEND], expected_revision=0)
    assert reason(api.set(members=[STRANGER], expected_revision=0)) == "stale_revision"
    assert reason(api.set(policy="owner_only", expected_revision=0)) == "stale_revision"
    assert [m["id"] for m in api.get()["members"]] == [OWNER_ID, FRIEND]


def test_approving_with_a_stale_revision_keeps_the_entry_and_the_allowlist(rig):
    api, gate, _ = rig
    gate.admitted(gate.message(STRANGER))
    assert reason(api.rpc("chat.audience.approve", user_id=STRANGER, expected_revision=3)) == "stale_revision"
    assert [p["user_id"] for p in api.get()["pending"]] == [STRANGER] and env_file("DISCORD_ALLOWED_USERS") == OWNER_ID


def test_when_the_gateway_cannot_apply_the_change_the_old_allowlist_is_kept(rig):
    api, gate, kit = rig
    kit.runtime.answers = False
    failed = api.set(members=[FRIEND], role_ids=[ROLE], expected_revision=0)
    assert reason(failed) == "apply_failed"
    kit.runtime.answers = True
    got = api.get()
    assert got["revision"] == 0 and [m["id"] for m in got["members"]] == [OWNER_ID] and got["role_ids"] == []
    assert env_file("DISCORD_ALLOWED_USERS") == OWNER_ID and env_file("DISCORD_ALLOWED_ROLES") is None
    assert gate.admitted(gate.message(FRIEND)) is False


def test_when_the_gateway_cannot_apply_the_change_the_channel_settings_are_put_back(rig):
    api, _, kit = rig
    kit.runtime.answers = False
    assert reason(api.set(channel_ids=[CHANNEL], require_mention=False, expected_revision=0)) == "apply_failed"
    kit.runtime.answers = True
    records = store_for().records()
    assert records.get(Defaults("discord")) is None or (
        records[Defaults("discord")].enabled is None and records[Defaults("discord")].mode is None)
    assert api.get()["channel_ids"] == [] and api.get()["require_mention"] is True


def test_when_the_adapter_does_not_come_back_online_the_old_allowlist_is_kept(rig):
    api, _, kit = rig
    kit.runtime.after_reload = ("fatal", "discord_auth_error")
    assert reason(api.set(members=[FRIEND], expected_revision=0)) == "apply_failed"
    kit.runtime.after_reload = ("connected", None)
    assert env_file("DISCORD_ALLOWED_USERS") == OWNER_ID and api.get()["revision"] == 0


def test_only_the_owner_connection_may_read_or_change_access(rig):
    api, gate, _ = rig
    gate.admitted(gate.message(STRANGER))
    token = _connection_profile_home.set("/some/profiles/bee")
    try:
        calls = [("chat.audience.get", {}), ("chat.audience.set", {"policy": "listed", "members": [FRIEND], "expected_revision": 0}),
                 ("chat.audience.approve", {"user_id": STRANGER, "expected_revision": 0}),
                 ("chat.audience.dismiss", {"user_id": STRANGER})]
        for name, params in calls:
            error = api.rpc(name, **params)["error"]
            assert error["code"] == 4403 and error["data"]["reason"] == "owner_only"
    finally:
        _connection_profile_home.reset(token)
    assert env_file("DISCORD_ALLOWED_USERS") == OWNER_ID and [p["user_id"] for p in api.get()["pending"]] == [STRANGER]


def test_a_discord_audience_refuses_full_access_ids_and_never_reports_them(rig):
    api, _, _ = rig
    assert reason(api.set(members=[FRIEND], full_access=[FRIEND], expected_revision=0)) == "invalid_input"
    assert api.get()["revision"] == 0 and api.get().get("full_access") is None
    assert api.set(members=[FRIEND], full_access=[], expected_revision=0)["result"]["revision"] == 1


def test_a_bot_without_a_discord_install_is_refused(rig):
    api, _, _ = rig
    for name, params in [("chat.audience.get", {}), ("chat.audience.set", {"policy": "listed", "expected_revision": 0}),
                         ("chat.audience.approve", {"user_id": STRANGER, "expected_revision": 0}),
                         ("chat.audience.dismiss", {"user_id": STRANGER})]:
        assert reason(api.rpc(name, profile="other", **params)) == "no_installation"


def test_an_allowed_channel_does_not_admit_strangers_while_users_are_listed(rig):
    api, gate, _ = rig
    api.set(channel_ids=["777"], expected_revision=0)
    guild = SimpleNamespace(id=int(GUILD_ID), get_member=lambda _uid: None)
    assert gate.admitted(gate.message(STRANGER, guild=guild, channel_id=777)) is False
