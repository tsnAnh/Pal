from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from cron import suggestions
from cron.jobs import load_jobs, use_cron_store
from hermes_cli.profiles import create_profile, get_profile_dir
from hermes_constants import reset_hermes_home_override, set_hermes_home_override
from hermes_time import now
from tui_gateway import cron_offers, server
from tui_gateway.contracts import EVENTS, METHODS


@pytest.fixture
def bots(tmp_path, monkeypatch) -> Path:
    home = tmp_path / ".hermes"
    home.mkdir()
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setattr(server, "_hermes_home", home)
    create_profile("scout", no_alias=True, no_skills=True)
    create_profile("pilot", no_alias=True, no_skills=True)
    return home


def _call(verb: str, profile: str = "scout", **params) -> dict:
    name = f"cron.offers.{verb}"
    request = {"profile": profile, **params}
    METHODS[name].params.model_validate(request)
    response = server._methods[name](1, request)
    assert "error" not in response, response.get("error")
    return METHODS[name].result.model_validate(response["result"]).model_dump(mode="json")


def _offer(title: str, session_id: str = "chat-1", *, schedule: str = "0 8 * * *", profile: str = "scout", **details) -> str:
    token = set_hermes_home_override(str(get_profile_dir(profile)))
    try:
        record, refused = suggestions.try_add_suggestion(
            title=title, description="", source="bot", dedup_key=title, details={"session_id": session_id, **details},
            job_spec={"prompt": title, "schedule": schedule, "name": title, "deliver": "local"})
    finally:
        reset_hermes_home_override(token)
    assert refused is None
    return record["id"]


def _jobs(profile: str) -> list[dict]:
    with use_cron_store(get_profile_dir(profile)):
        return load_jobs()


def _backdate(profile: str, by: timedelta) -> None:
    path = Path(cron_offers.store_path(get_profile_dir(profile)))
    stored = json.loads(path.read_text(encoding="utf-8"))
    for record in stored["suggestions"]:
        record["created_at"] = (now() - by).isoformat()
    path.write_text(json.dumps(stored), encoding="utf-8")


def test_offers_belong_to_one_bot_and_one_chat(bots):
    first, second = _offer("Morning brief"), _offer("Evening brief", "chat-2")
    listed = _call("list")["offers"]
    assert [offer["id"] for offer in listed] == [first, second]
    assert listed[0]["title"] == "Morning brief" and listed[0]["when"] and listed[0]["status"] == "pending"
    assert [offer["id"] for offer in _call("list", session_id="chat-2")["offers"]] == [second]
    assert _call("list", "pilot")["offers"] == []
    assert _call("accept", "pilot", id=first) == {"ok": False, "status": None, "job_id": None, "reason": "not_found",
                                                     "first_run_at": None}


def test_an_accept_creates_one_routine_and_a_retry_names_it(bots):
    offer = _offer("Morning brief")
    accepted = _call("accept", id=offer)
    assert accepted["ok"] is True and accepted["status"] == "accepted"
    assert [job["id"] for job in _jobs("scout")] == [accepted["job_id"]]
    assert _call("accept", id=offer) == {**accepted, "ok": False, "reason": "already_accepted"}
    assert _call("dismiss", id=offer)["reason"] == "already_accepted"
    assert len(_jobs("scout")) == 1 and _jobs("pilot") == [] and _call("list")["offers"] == []


def test_answered_offers_come_back_only_when_asked_for_and_name_their_turn(bots):
    added, turned_down = _offer("Morning brief", tool_call_id="call-1"), _offer("Evening brief", tool_call_id="call-2")
    waiting, elsewhere = _offer("Week ahead"), _offer("Other chat", "chat-2")
    first_run_at = _call("accept", id=added)["first_run_at"]
    _call("dismiss", id=turned_down)

    assert [row["id"] for row in _call("list", session_id="chat-1")["offers"]] == [waiting]
    shown = _call("list", session_id="chat-1", include_settled=True)["offers"]
    assert [(row["id"], row["status"], row["tool_call_id"]) for row in shown] == [
        (added, "accepted", "call-1"), (turned_down, "dismissed", "call-2"), (waiting, "pending", None)]
    assert first_run_at and shown[0]["first_run_at"] == first_run_at == _jobs("scout")[0]["next_run_at"]
    assert elsewhere in [row["id"] for row in _call("list", include_settled=True)["offers"]]


def test_the_switch_stops_new_offers_of_one_bot_and_keeps_the_waiting_ones(bots):
    waiting = _offer("Morning brief")
    assert _call("list")["enabled"] is True
    assert _call("set_enabled", enabled=False) == {"enabled": False}

    token = set_hermes_home_override(str(get_profile_dir("scout")))
    try:
        _record, refused = suggestions.try_add_suggestion(
            title="Evening brief", description="", source="bot", dedup_key="evening", job_spec={})
    finally:
        reset_hermes_home_override(token)
    assert refused == suggestions.REFUSED_POLICY
    listed = _call("list")
    assert listed["enabled"] is False and [row["id"] for row in listed["offers"]] == [waiting]
    assert _call("list", "pilot")["enabled"] is True
    assert _call("set_enabled", enabled=True) == {"enabled": True} == _call("set_enabled", enabled=True)


def test_only_an_exact_id_answers_an_offer(bots):
    offer = _offer("Morning brief")
    for ref in ("1", "Morning brief", ""):
        assert _call("accept", id=ref)["reason"] == "not_found"
        assert _call("dismiss", id=ref)["reason"] == "not_found"
    assert _jobs("scout") == [] and [row["id"] for row in _call("list")["offers"]] == [offer]


def test_a_dismissed_an_expired_and_an_impossible_offer_say_why(bots):
    dismissed, impossible = _offer("Morning brief"), _offer("Broken", schedule="whenever the mood strikes")
    assert _call("dismiss", id=dismissed) == {"ok": True, "status": "dismissed", "job_id": None, "reason": None,
                                                "first_run_at": None}
    assert _call("accept", id=dismissed)["reason"] == "already_dismissed"
    assert _call("accept", id=impossible)["reason"] == "invalid_job"
    late = _offer("Evening brief")
    _backdate("scout", suggestions.OFFER_LIFETIME + timedelta(hours=1))
    assert _call("accept", id=late) == {"ok": False, "status": "expired", "job_id": None, "reason": "expired",
                                           "first_run_at": None}
    assert _jobs("scout") == []


def test_viewers_of_the_bot_hear_every_move_of_an_offer(bots, monkeypatch):
    frames: list[tuple[str, dict]] = []
    scout = SimpleNamespace(skin_home=server._skin_home_for(str(get_profile_dir("scout"))),
                            write=lambda frame: frames.append(("scout", frame["params"])))
    pilot = SimpleNamespace(skin_home=server._skin_home_for(str(get_profile_dir("pilot"))),
                            write=lambda frame: frames.append(("pilot", frame["params"])))
    monkeypatch.setattr(server, "_live_transports", [scout, pilot])
    monkeypatch.setattr(server, "_offer_feed", None)
    monkeypatch.setattr(server, "_watched_homes", lambda: (bots, get_profile_dir("scout"), get_profile_dir("pilot")))

    def heard() -> list[tuple[str, str]]:
        frames.clear()
        server._broadcast_offer_changes()
        assert {who for who, _params in frames} <= {"scout"}
        assert all(params["type"] == "cron.offers.changed" and params["payload"]["profile"] == "scout"
                   for _who, params in frames)
        for _who, params in frames:
            EVENTS["cron.offers.changed"].payload.model_validate(params["payload"])
        return [(row["id"], row["status"]) for _who, params in frames for row in params["payload"]["offers"]]

    before = _offer("Already there")
    assert heard() == []
    made = _offer("Morning brief")
    assert heard() == [(made, "pending")]
    assert heard() == []
    _call("accept", id=made)
    assert heard() == [(made, "accepted")]
    _call("dismiss", id=before)
    assert heard() == [(before, "dismissed")]


def test_a_viewer_hears_an_offer_when_the_gateway_home_is_reached_through_a_link(bots, tmp_path, monkeypatch):
    linked = tmp_path / "linked"
    linked.symlink_to(bots, target_is_directory=True)
    monkeypatch.setenv("HERMES_HOME", str(linked))
    monkeypatch.setattr(server, "_hermes_home", linked)
    heard: list[dict] = []
    viewer = SimpleNamespace(skin_home=server._skin_home_for(str((bots / "profiles" / "scout").resolve())), write=heard.append)
    monkeypatch.setattr(server, "_live_transports", [viewer])
    for spelling in (bots, linked):
        monkeypatch.setattr("hermes_cli.profiles.get_profile_dir", lambda name, root=spelling: root / "profiles" / name)
        server._broadcast_profile_event("cron.offers.changed", {"profile": "scout", "offers": []}, "scout")
    assert len(heard) == 2


def test_an_offer_that_runs_out_with_no_file_write_is_announced_when_it_does(bots, monkeypatch):
    home = get_profile_dir("scout")
    feed = cron_offers.OfferFeed()
    feed.changes([home])
    assert feed.next_expiry() is None
    offer = _offer("Morning brief")
    feed.changes([home])
    waits = feed.next_expiry() - cron_offers.time.monotonic()
    assert abs(waits - suggestions.OFFER_LIFETIME.total_seconds()) < 60

    monkeypatch.setattr(suggestions, "_hermes_now", lambda: now() + suggestions.OFFER_LIFETIME + timedelta(minutes=1))
    assert [row for move in feed.changes([home]) for row in move.offers] == [
        {"id": offer, "status": "expired", "session_id": "chat-1"}]
    assert feed.next_expiry() is None
