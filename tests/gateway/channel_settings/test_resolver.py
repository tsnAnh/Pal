from __future__ import annotations

from gateway.channel_settings.resolver import resolve, store_for
from gateway.channel_settings.types import (
    BUILTIN_VALUES,
    LEGACY_SPACE,
    Builtin,
    Channel,
    Defaults,
    Mode,
    Space,
)
from hermes_scope import push_state


def test_no_records_resolves_to_builtin(home):
    effective = resolve("discord", "g1", "c1")
    assert effective.values == BUILTIN_VALUES
    assert set(effective.sources.values()) == {Builtin()}


def test_precedence_builtin_defaults_space_channel_with_sources(home):
    store = store_for(home)
    store.update(Defaults("discord"), {"instructions": "defaults", "model": "dm", "mode": "free", "enabled": False})
    store.update(Space("discord", "g1"), {"instructions": "space", "model": "sm", "enabled": True})
    store.update(Channel("discord", "g1", "c1"), {"instructions": "channel"})
    effective = resolve("discord", "g1", "c1")
    assert effective.values.instructions == "channel"
    assert effective.values.model == "sm"
    assert effective.values.enabled is True
    assert effective.values.mode is Mode.FREE
    assert effective.values.skills == ()
    assert effective.sources["instructions"] == Channel("discord", "g1", "c1")
    assert effective.sources["model"] == Space("discord", "g1")
    assert effective.sources["mode"] == Defaults("discord")
    assert effective.sources["skills"] == Builtin()
    other = resolve("discord", "g1", "c2")
    assert other.values.instructions == "space" and other.sources["instructions"] == Space("discord", "g1")


def test_platforms_and_spaces_are_isolated(home):
    store = store_for(home)
    store.update(Defaults("slack"), {"enabled": False})
    store.update(Space("discord", "g1"), {"mode": "free"})
    assert resolve("discord", "g1", "c1").values.enabled is True
    assert resolve("discord", "g2", "c1").values.mode is Mode.MENTION
    assert resolve("slack", "t1", "c1").values.enabled is False


def test_legacy_wildcard_record_applies_in_any_space_and_exact_space_wins(home):
    store = store_for(home)
    store.update(Channel("discord", LEGACY_SPACE, "c1"), {"mode": "free", "instructions": "legacy"})
    store.update(Space("discord", "g1"), {"instructions": "space"})
    assert resolve("discord", "g9", "c1").values.mode is Mode.FREE
    assert resolve("discord", "g1", "c1").values.instructions == "legacy"
    store.update(Channel("discord", "g1", "c1"), {"instructions": "exact"})
    assert resolve("discord", "g1", "c1").values.instructions == "exact"
    assert resolve("discord", "g1", "c1").values.mode is Mode.FREE


def test_aliases_are_tried_after_the_channel_id_in_order(home):
    store = store_for(home)
    store.update(Channel("discord", LEGACY_SPACE, "general"), {"instructions": "by name"})
    store.update(Channel("discord", LEGACY_SPACE, "parent"), {"instructions": "by parent", "mode": "free"})
    assert resolve("discord", "g1", "thread", aliases=("parent", "general")).values.instructions == "by parent"
    store.update(Channel("discord", LEGACY_SPACE, "thread"), {"instructions": "by id"})
    assert resolve("discord", "g1", "thread", aliases=("parent", "general")).values.instructions == "by id"
    assert resolve("discord", "g1", "thread", aliases=("parent",)).values.mode is Mode.FREE


def test_dm_without_space_skips_space_level(home):
    store_for(home).update(Defaults("slack"), {"model": "d"})
    assert resolve("slack", None, "D1").values.model == "d"


def test_changes_from_another_writer_are_visible_without_restart(home):
    assert resolve("slack", "t", "c").values.enabled is True
    store_for(home).update(Channel("slack", "t", "c"), {"enabled": False})
    assert resolve("slack", "t", "c").values.enabled is False


def test_home_none_follows_the_current_profile_scope(home, tmp_path):
    other = tmp_path / "other-profile"
    other.mkdir()
    store_for(other).update(Defaults("discord"), {"enabled": False})
    assert resolve("discord", "g", "c").values.enabled is True
    with push_state(home=str(other)):
        assert resolve("discord", "g", "c").values.enabled is False
    assert resolve("discord", "g", "c", home=other).values.enabled is False
    assert resolve("discord", "g", "c").values.enabled is True


def test_first_open_migrates_once_and_marks_the_store(home):
    (home / "config.yaml").write_text("discord:\n  allowed_channels: '111'\n")
    assert resolve("discord", "g", "111").values.enabled is True
    assert resolve("discord", "g", "222").values.enabled is False
    assert "allowed_channels" not in (home / "config.yaml").read_text()
    assert store_for(home).migration == "done"
