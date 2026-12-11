from __future__ import annotations

import pytest

from gateway.channel_settings import service
from gateway.channel_settings.store import InvalidChange, StaleRevision
from gateway.channel_settings.types import Channel, Defaults, Space

NULLS = {"enabled": None, "instructions": None, "model": None, "skills": None, "mode": None, "audience": None}


def test_scope_from_wire_levels():
    assert service.scope_from_wire("slack") == Defaults("slack")
    assert service.scope_from_wire("slack", "T1") == Space("slack", "T1")
    assert service.scope_from_wire("discord", "g", "c") == Channel("discord", "g", "c")


@pytest.mark.parametrize("args", [("telegram",), ("discord", None, "c"), ("discord", 5), ("discord", "g", 7), (None,)])
def test_scope_from_wire_rejects_bad_input(args):
    with pytest.raises(ValueError):
        service.scope_from_wire(*args)


def test_read_of_untouched_scope(home):
    body = service.read(home, Channel("discord", "g", "c"))
    assert body["scope"] == {"level": "channel", "platform": "discord", "space_id": "g", "channel_id": "c"}
    assert body["settings"] == NULLS
    assert body["revision"] == 0
    assert body["effective"]["values"] == {
        "enabled": True, "instructions": "", "model": "", "skills": [], "mode": "mention", "audience": "owner"}
    assert set(map(str, body["effective"]["sources"].values())) == {str({"level": "builtin"})}


def test_write_round_trip_reports_own_values_and_effective_sources(home):
    service.write(home, Defaults("discord"), {"mode": "free", "skills": ["a"]}, None)
    body = service.write(home, Channel("discord", "g", "c"), {"enabled": False, "instructions": "x"}, 1)
    assert body["revision"] == 2
    assert body["settings"] == {**NULLS, "enabled": False, "instructions": "x"}
    assert body["effective"]["values"]["mode"] == "free"
    assert body["effective"]["sources"]["mode"] == {"level": "defaults", "platform": "discord"}
    assert body["effective"]["sources"]["enabled"]["channel_id"] == "c"
    assert body["effective"]["sources"]["model"] == {"level": "builtin"}
    cleared = service.write(home, Channel("discord", "g", "c"), {"enabled": None}, 2)
    assert cleared["settings"]["enabled"] is None and cleared["effective"]["values"]["enabled"] is True


def test_invalid_and_stale_writes_change_nothing(home):
    scope = Channel("slack", "t", "c")
    service.write(home, scope, {"instructions": "keep"}, None)
    with pytest.raises(InvalidChange):
        service.write(home, scope, {"instructions": "no", "mode": "loud"}, 1)
    with pytest.raises(StaleRevision):
        service.write(home, scope, {"instructions": "no"}, 0)
    with pytest.raises(StaleRevision):
        service.remove(home, scope, 0)
    body = service.read(home, scope)
    assert body["settings"]["instructions"] == "keep" and body["revision"] == 1


def test_remove_returns_everything_to_inherit(home):
    scope = Space("discord", "g")
    service.write(home, scope, {"model": "m", "mode": "free"}, None)
    body = service.remove(home, scope, 1)
    assert body["settings"] == NULLS and body["revision"] == 2


def test_spaces_body_fills_enabled_and_mode_from_the_effective_chain(home):
    service.write(home, Defaults("discord"), {"enabled": False}, None)
    service.write(home, Channel("discord", "g", "c1"), {"enabled": True, "mode": "free"}, None)
    service.write(home, Channel("discord", "*", "random"), {"enabled": True}, None)
    live = [service.LiveSpace("discord", "g", "Guild", [
        service.LiveChannel("c1", "general", "text"),
        service.LiveChannel("c2", "dev", "private"),
        service.LiveChannel("c3", "random", "text")])]
    body = service.spaces_body(home, live)
    assert body["revision"] == 3
    channels = {c["id"]: c for c in body["spaces"][0]["channels"]}
    assert (channels["c1"]["enabled"], channels["c1"]["mode"]) == (True, "free")
    assert (channels["c2"]["enabled"], channels["c2"]["mode"]) == (False, "mention")
    assert channels["c3"]["enabled"] is True
    assert channels["c2"]["kind"] == "private" and body["spaces"][0]["name"] == "Guild"
