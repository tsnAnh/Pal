from __future__ import annotations

import json

import pytest

from gateway.channel_settings import migration
from gateway.channel_settings.migration import BACKUP_FILENAME, migrate_legacy
from gateway.channel_settings.resolver import resolve
from gateway.channel_settings.store import ChannelSettingsStore
from gateway.channel_settings.types import Channel, Defaults, Mode
from hermes_cli.config import read_user_config_raw

FULL_CONFIG = """\
discord:
  require_mention: false
  free_response_channels: "11, 12"
  allowed_channels:
    - 11
    - "13"
  channel_prompts:
    "11": "be brief"
    "14": "  "
  channel_skill_bindings:
    - id: "11"
      skills: [alpha, beta, alpha]
    - id: "13"
      skill: gamma
  ignored_channels: "99"
  auto_thread: true
slack:
  require_mention: "false"
  free_response_channels: '["S1", "S2"]'
  require_mention_channels: S2
  allowed_channels: S1,S2,S3
  channel_prompts:
    S3: slack prompt
telegram:
  free_response_channels: "keep"
"""


def store_at(home):
    return ChannelSettingsStore(home / "channel_settings.json")


def backup(home):
    return json.loads((home / BACKUP_FILENAME).read_text())


def test_all_legacy_key_kinds_map_to_the_store(home):
    (home / "config.yaml").write_text(FULL_CONFIG)
    store = store_at(home)
    migrate_legacy(home, store)
    records = store.records()
    wild = lambda platform, cid: records.get(Channel(platform, "*", cid))
    assert records[Defaults("discord")].mode is Mode.FREE and records[Defaults("discord")].enabled is False
    assert wild("discord", "11").mode is Mode.FREE and wild("discord", "11").enabled is True
    assert wild("discord", "11").instructions == "be brief"
    assert wild("discord", "11").skills == ("alpha", "beta")
    assert wild("discord", "12").enabled is True and wild("discord", "12").mode is Mode.FREE
    assert wild("discord", "13").enabled is True and wild("discord", "13").skills == ("gamma",)
    assert wild("discord", "14") is None
    assert records[Defaults("slack")].mode is Mode.FREE and records[Defaults("slack")].enabled is False
    assert wild("slack", "S1").mode is Mode.FREE
    assert wild("slack", "S2").mode is Mode.MENTION
    assert wild("slack", "S3").enabled is True and wild("slack", "S3").instructions == "slack prompt"
    assert store.migration == "done"


def test_backup_written_and_old_keys_deleted_others_untouched(home):
    (home / "config.yaml").write_text(FULL_CONFIG)
    (home / ".env").write_text("DISCORD_BOT_TOKEN=keepme\nSLACK_REQUIRE_MENTION_CHANNELS=S9\nDISCORD_REQUIRE_MENTION=false\n")
    migrate_legacy(home, store_at(home))
    saved = backup(home)
    assert saved["discord"]["free_response_channels"] == "11, 12"
    assert saved["slack"]["channel_prompts"] == {"S3": "slack prompt"}
    config = read_user_config_raw(home / "config.yaml")
    assert config["discord"] == {"ignored_channels": "99", "auto_thread": True}
    assert "slack" not in config
    assert config["telegram"] == {"free_response_channels": "keep"}
    env = (home / ".env").read_text()
    assert "DISCORD_BOT_TOKEN=keepme" in env
    assert "REQUIRE_MENTION" not in env


def test_env_values_migrate_and_config_wins_over_env(home):
    (home / "config.yaml").write_text("discord:\n  free_response_channels: '1'\n")
    (home / ".env").write_text(
        "DISCORD_FREE_RESPONSE_CHANNELS=2\nDISCORD_ALLOWED_CHANNELS=2,3\nSLACK_REQUIRE_MENTION=0\n"
        "SLACK_FREE_RESPONSE_CHANNELS=*\nSLACK_ALLOWED_CHANNELS=*\n")
    store = store_at(home)
    migrate_legacy(home, store)
    records = store.records()
    assert records[Channel("discord", "*", "1")].mode is Mode.FREE
    assert records[Channel("discord", "*", "2")].enabled is True and Channel("discord", "*", "2") in records
    assert records[Channel("discord", "*", "2")].mode is None
    assert records[Channel("discord", "*", "3")].enabled is True
    assert records[Defaults("discord")].enabled is False
    assert records[Defaults("slack")].mode is Mode.FREE and records[Defaults("slack")].enabled is None
    assert (home / ".env").read_text().strip() == ""


def test_profile_without_legacy_keys_only_gets_the_marker(home):
    (home / "config.yaml").write_text("discord:\n  ignored_channels: '5'\n")
    store = store_at(home)
    migrate_legacy(home, store)
    assert store.records() == {} and store.migration == "done" and store.revision == 0
    assert not (home / BACKUP_FILENAME).exists()
    assert read_user_config_raw(home / "config.yaml") == {"discord": {"ignored_channels": "5"}}


def test_second_run_is_a_noop_and_does_not_reread_removed_keys(home):
    (home / "config.yaml").write_text(FULL_CONFIG)
    store = store_at(home)
    migrate_legacy(home, store)
    before = store.path.read_bytes()
    (home / "config.yaml").write_text("discord:\n  free_response_channels: '77'\n")
    migrate_legacy(home, store_at(home))
    assert store.path.read_bytes() == before
    assert "free_response_channels" in (home / "config.yaml").read_text()


def test_crash_before_store_write_reruns_cleanly(home, monkeypatch):
    (home / "config.yaml").write_text(FULL_CONFIG)
    store = store_at(home)

    def boom(*args, **kwargs):
        raise OSError("crash")

    with monkeypatch.context() as patch:
        patch.setattr(ChannelSettingsStore, "commit_migration", boom)
        with pytest.raises(OSError):
            migrate_legacy(home, store)
    assert store.migration is None and "free_response_channels" in (home / "config.yaml").read_text()
    migrate_legacy(home, store_at(home))
    assert store.migration == "done" and Channel("discord", "*", "12") in store.records()


def test_crash_between_store_write_and_key_deletion_finishes_without_changing_store(home, monkeypatch):
    (home / "config.yaml").write_text(FULL_CONFIG)
    (home / ".env").write_text("DISCORD_ALLOWED_CHANNELS=555\n")
    store = store_at(home)
    with monkeypatch.context() as patch:
        patch.setattr(migration, "_delete_legacy_keys", lambda home: (_ for _ in ()).throw(OSError("crash")))
        with pytest.raises(OSError):
            migrate_legacy(home, store)
    assert store.migration == "pending"
    records_before = store.records()
    assert "allowed_channels" in (home / "config.yaml").read_text()
    migrate_legacy(home, store_at(home))
    assert store.migration == "done" and store.records() == records_before
    assert "allowed_channels" not in (home / "config.yaml").read_text()
    assert "DISCORD_ALLOWED_CHANNELS" not in (home / ".env").read_text()


def test_enabled_channels_are_never_lost(home):
    (home / "config.yaml").write_text(
        "discord:\n  allowed_channels: [1, 2]\n  free_response_channels: [3]\n"
        "slack:\n  allowed_channels: 'A'\n")
    resolve("discord", "g", "1")
    assert [resolve("discord", "g", c).values.enabled for c in ("1", "2", "3", "4")] == [True, True, True, False]
    assert [resolve("slack", "t", c).values.enabled for c in ("A", "B")] == [True, False]
    assert resolve("discord", "g", "3").values.mode is Mode.FREE
    assert resolve("discord", "g", "1").values.mode is Mode.MENTION


def test_another_profiles_env_is_cleaned_from_its_own_file(home, tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    (other / ".env").write_text("DISCORD_FREE_RESPONSE_CHANNELS=9\n")
    (home / ".env").write_text("DISCORD_FREE_RESPONSE_CHANNELS=keep-here\n")
    store = store_at(other)
    migrate_legacy(other, store)
    assert store.records()[Channel("discord", "*", "9")].mode is Mode.FREE
    assert (other / ".env").read_text().strip() == ""
    assert (home / ".env").read_text() == "DISCORD_FREE_RESPONSE_CHANNELS=keep-here\n"
