from __future__ import annotations

import json
import threading

import pytest

import utils.files
from gateway.channel_settings.store import (
    ChannelSettingsStore,
    InvalidChange,
    StaleRevision,
    StoreCorrupt,
)
from gateway.channel_settings.types import Audience, Channel, Defaults, Mode, Space

CHANNEL = Channel("discord", "g1", "c1")


@pytest.fixture
def store(home):
    return ChannelSettingsStore(home / "channel_settings.json")


def test_update_persists_typed_values_and_bumps_revision_once_per_write(store):
    assert store.revision == 0
    revision = store.update(CHANNEL, {"enabled": True, "mode": "free", "skills": [" a ", "b", "a", ""], "audience": "guests"})
    assert revision == store.revision == 1
    settings = ChannelSettingsStore(store.path).get(CHANNEL)
    assert (settings.enabled, settings.mode, settings.skills, settings.audience) == (
        True, Mode.FREE, ("a", "b"), Audience.GUESTS)
    assert store.update(Space("discord", "g1"), {"model": "m"}) == 2


def test_none_returns_field_to_inherit_and_empty_record_is_dropped(store):
    store.update(CHANNEL, {"instructions": "hi", "mode": "free"})
    store.update(CHANNEL, {"instructions": None})
    assert store.get(CHANNEL).instructions is None and store.get(CHANNEL).mode is Mode.FREE
    store.update(CHANNEL, {"mode": None})
    assert CHANNEL not in store.records()
    assert json.loads(store.path.read_text())["records"] == []


def test_identical_update_is_not_a_write(store):
    store.update(CHANNEL, {"enabled": True})
    assert store.update(CHANNEL, {"enabled": True}) == 1


@pytest.mark.parametrize("changes", [
    {"enabled": "yes"}, {"enabled": 1}, {"instructions": 3}, {"model": ["x"]}, {"skills": "a"},
    {"skills": ["a", 2]}, {"mode": "loud"}, {"audience": "everyone"}, {"nope": True},
    {"enabled": True, "mode": "bad"},
])
def test_invalid_change_writes_nothing(store, changes):
    store.update(CHANNEL, {"instructions": "keep"})
    before = store.path.read_bytes()
    with pytest.raises(InvalidChange):
        store.update(CHANNEL, changes)
    assert store.path.read_bytes() == before


def test_invalid_scope_is_rejected(store):
    with pytest.raises(InvalidChange):
        store.update(Channel("discord", "g1", " "), {"enabled": True})
    with pytest.raises(InvalidChange):
        store.update(Defaults("telegram"), {"enabled": True})
    assert not store.path.exists()


def test_stale_revision_is_rejected_and_nothing_changes(store):
    store.update(CHANNEL, {"enabled": True})
    with pytest.raises(StaleRevision) as caught:
        store.update(CHANNEL, {"enabled": False}, expected_revision=0)
    assert caught.value.current == 1
    with pytest.raises(StaleRevision):
        store.delete(CHANNEL, expected_revision=0)
    assert store.get(CHANNEL).enabled is True
    assert store.update(CHANNEL, {"enabled": False}, expected_revision=1) == 2


def test_delete_removes_record_and_keeps_revision_monotonic(store):
    store.update(CHANNEL, {"enabled": True})
    assert store.delete(CHANNEL) == 2
    assert store.records() == {}
    assert store.delete(CHANNEL) == 2
    assert store.update(CHANNEL, {"enabled": True}) == 3


def test_failed_replace_leaves_previous_file_and_revision(store, monkeypatch):
    store.update(CHANNEL, {"instructions": "old"})
    before = store.path.read_bytes()

    def boom(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(utils.files, "atomic_replace", boom)
    with pytest.raises(OSError):
        store.update(CHANNEL, {"instructions": "new"})
    monkeypatch.undo()
    assert store.path.read_bytes() == before
    assert store.revision == 1 and store.get(CHANNEL).instructions == "old"
    assert [p.name for p in store.path.parent.iterdir() if p.suffix == ".tmp"] == []


@pytest.mark.parametrize("content", [b"{not json", b"[]", b'{"version": 9, "revision": 0, "records": []}',
                                     b'{"version": 1, "revision": 0, "records": [{"scope": {"level": "x"}, "settings": {}}]}'])
def test_corrupt_file_raises_and_is_never_overwritten(store, content):
    store.path.write_bytes(content)
    with pytest.raises(StoreCorrupt):
        store.snapshot()
    with pytest.raises(StoreCorrupt):
        store.update(CHANNEL, {"enabled": True})
    assert store.path.read_bytes() == content


def test_external_change_is_seen_without_restart(store):
    other = ChannelSettingsStore(store.path)
    assert store.get(CHANNEL).enabled is None
    other.update(CHANNEL, {"enabled": False})
    assert store.get(CHANNEL).enabled is False and store.revision == 1


def test_concurrent_writers_do_not_lose_updates(home):
    path = home / "channel_settings.json"
    ids = [f"c{i}" for i in range(24)]
    errors = []

    def writer(channel_id):
        try:
            ChannelSettingsStore(path).update(Channel("slack", "t", channel_id), {"enabled": True})
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=writer, args=(i,)) for i in ids]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    final = ChannelSettingsStore(path)
    assert errors == []
    assert final.revision == len(ids)
    assert {s.channel_id for s in final.records()} == set(ids)
