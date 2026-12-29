import json
from contextlib import contextmanager
from datetime import timedelta
from threading import Barrier, Thread
from types import SimpleNamespace

import pytest

from agent.turn_author import owner_turn
from approval.context import reset_current_observability_context, set_current_observability_context
from cron import jobs, suggestions
from cron.offer_text import offer_sends_to
from gateway import session_context
from hermes_time import now
from tools.cronjob_tools import _cronjob_handler

PROMPT = "Check the train status and tell me if it is late."


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    for name in ("HERMES_CRON_SESSION", "HERMES_SINGLE_QUERY_SESSION", "HERMES_SESSION_PLATFORM"):
        monkeypatch.delenv(name, raising=False)
    return tmp_path


@contextmanager
def turn(turn_id="turn-1", *, synthetic=False, author=None):
    tokens = set_current_observability_context(turn_id=turn_id, tool_call_id="call", session_id="sess")
    try:
        with owner_turn(author, synthetic=synthetic, platform="cli", unattended=False):
            yield
    finally:
        reset_current_observability_context(tokens)


def offer(turn_id="turn-1", **args):
    with turn(turn_id):
        return call(**args)


def call(**args):
    return json.loads(_cronjob_handler(
        {"action": "offer", "prompt": PROMPT, "schedule": "0 8 * * *", **args}, session_id="sess"))


def test_an_offer_schedules_nothing_and_shows_the_whole_job(home):
    result = offer(repeat=3)

    assert result["success"] and result["offered"]
    assert jobs.load_jobs() == []
    [view] = suggestions.pending_views()
    assert view["id"] == result["offer_id"] and view["session_id"] == "sess" and view["status"] == "pending"
    assert view["task"] == PROMPT and view["tool_call_id"] == "call"
    assert "8:00 AM" in view["when"] and "3 runs" in view["when"]


@pytest.mark.parametrize("chat,place", [
    ({"platform": "local", "chat_id": "chat-1"}, "This chat"), ({}, "Saved in the routine's history")])
def test_a_waiting_offer_names_the_place_its_routine_sends_to(home, chat, place):
    tokens = session_context.set_session_vars(**chat)
    try:
        told = offer()
    finally:
        session_context.clear_session_vars(tokens)
    [view] = suggestions.pending_views()
    job = suggestions.accept_suggestion(told["offer_id"])
    assert [told["sends_to"], view["sends_to"], offer_sends_to(job)] == [place] * 3


def test_an_offer_that_create_would_refuse_is_refused(home):
    assert not offer(schedule="not a time")["success"]
    assert not offer(prompt="")["success"]
    assert suggestions.load_suggestions() == []


def test_two_accepts_at_once_make_one_job(home):
    offer_id = offer()["offer_id"]
    start, made = Barrier(2), []

    def accept():
        start.wait()
        made.append(suggestions.accept_suggestion(offer_id))

    threads = [Thread(target=accept) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    [job] = jobs.load_jobs()
    assert [found["id"] for found in made] == [job["id"], job["id"]]
    assert job["created_by"] == "agent"


def test_an_accept_cut_off_after_the_job_was_saved_finds_it_again(home, monkeypatch):
    offer_id = offer()["offer_id"]
    with monkeypatch.context() as patch:
        patch.setattr(suggestions, "_save_raw", lambda _records: (_ for _ in ()).throw(OSError("disk full")))
        with pytest.raises(OSError):
            suggestions.accept_suggestion(offer_id)

    answer = suggestions.answer_suggestion(offer_id, accept=True)

    assert answer.status == "accepted" and len(jobs.load_jobs()) == 1


def test_the_first_answer_stands(home):
    dismissed, accepted = offer("t1")["offer_id"], offer("t2", prompt="Water the plants.")["offer_id"]
    assert suggestions.dismiss_suggestion(dismissed)
    assert suggestions.accept_suggestion(accepted)

    assert suggestions.accept_suggestion(dismissed) is None
    assert not suggestions.dismiss_suggestion(accepted)
    assert [job["id"] for job in jobs.load_jobs()] == [accepted]


@pytest.mark.parametrize("again", [
    {"schedule": "every 24h"}, {"prompt": f"  {PROMPT.upper()} "}, {"name": "Another name"},
])
def test_a_dismissed_routine_is_never_offered_again(home, again):
    suggestions.dismiss_suggestion(offer("t1", schedule="every 1d")["offer_id"])

    result = offer("t2", **{"schedule": "every 1d", **again})

    assert not result["success"] and "already offered" in result["error"]
    assert suggestions.list_pending() == []


def test_a_dismissed_reminder_does_not_come_back_at_another_minute(home):
    day = (now() + timedelta(days=3)).strftime("%Y-%m-%d")
    suggestions.dismiss_suggestion(offer("t1", schedule=f"{day}T09:00:00")["offer_id"])

    assert not offer("t2", schedule=f"{day}T10:30:00")["success"]


@pytest.mark.parametrize("setting", ["off", "maybe"])
def test_the_owners_switch_stops_offers(home, setting):
    (home / "config.yaml").write_text(f"cron:\n  proactive: {setting}\n")

    assert not offer()["success"]
    assert suggestions.load_suggestions() == []


@pytest.mark.parametrize("bound", [
    {"synthetic": True}, {"author": {"id": "bot:helper", "name": "Helper", "is_bot": True}}, {"turn_id": ""},
])
def test_only_the_owners_own_turn_may_offer(home, bound):
    with turn(**bound):
        assert not call()["success"]
    assert suggestions.load_suggestions() == []


@pytest.mark.parametrize("marker", ["HERMES_CRON_SESSION", "HERMES_SINGLE_QUERY_SESSION"])
def test_a_run_nobody_watches_may_not_offer(home, monkeypatch, marker):
    monkeypatch.setenv(marker, "1")

    assert not offer()["success"]
    assert suggestions.load_suggestions() == []


def test_a_prompt_hermes_wrote_itself_may_not_offer(home):
    event = SimpleNamespace(internal=False, message_id="m1", machine_authored=True)
    token = session_context._SESSION_TURN_EVENT.set(event)
    try:
        assert not offer()["success"]
    finally:
        session_context._SESSION_TURN_EVENT.reset(token)
    assert suggestions.load_suggestions() == []


@pytest.mark.parametrize("job", [
    {"deliver": "telegram:123"}, {"deliver": "all"}, {"deliver": "local,discord"}, {"failure_deliver": "slack:C1"},
    {"paused": True},
])
def test_an_offer_reports_only_to_its_own_person(home, job):
    assert not offer(**job)["success"]
    assert suggestions.load_suggestions() == []


def test_an_offer_never_runs_a_script(home):
    script = home / "scripts" / "check.py"
    script.parent.mkdir()
    script.write_text("print(1)")

    for job in ({"script": "check.py"}, {"script": "check.py", "no_agent": True}, {"monitor": "check.py"}):
        assert "script" in offer(**job)["error"]
    assert suggestions.load_suggestions() == []


def test_one_offer_per_turn_and_no_more_than_fit(home):
    assert offer("t0")["success"]
    assert not offer("t0", prompt="Another task.")["success"]
    for n in range(1, suggestions.MAX_PENDING):
        assert offer(f"t{n}", prompt=f"Task {n}.")["success"]

    assert not offer("last", prompt="One too many.")["success"]
    assert len(suggestions.list_pending()) == suggestions.MAX_PENDING


def test_a_failed_create_keeps_the_offer(home, monkeypatch):
    offer_id = offer()["offer_id"]
    with monkeypatch.context() as patch:
        patch.setattr(jobs, "save_jobs", lambda *_a, **_k: (_ for _ in ()).throw(ValueError("store refused")))
        with pytest.raises(ValueError, match="store refused"):
            suggestions.accept_suggestion(offer_id)

    assert [s["id"] for s in suggestions.list_pending()] == [offer_id]
    assert suggestions.accept_suggestion(offer_id)["id"] == offer_id


def _later(monkeypatch, delta):
    later = now() + delta
    monkeypatch.setattr(suggestions, "_hermes_now", lambda: later)
    monkeypatch.setattr(jobs, "_hermes_now", lambda: later)


def test_a_one_time_offer_keeps_the_moment_it_showed(home, monkeypatch):
    before = now()
    offer_id = offer(schedule="in 2h")["offer_id"]
    _later(monkeypatch, timedelta(hours=1))

    run_at = jobs._parse_aware(suggestions.accept_suggestion(offer_id)["next_run_at"])

    assert abs(run_at - before - timedelta(hours=2)) < timedelta(minutes=1)


@pytest.mark.parametrize("schedule, wait", [("in 2h", timedelta(hours=3)), ("0 8 * * *", timedelta(days=15))])
def test_an_offer_nobody_answered_in_time_is_not_scheduled(home, monkeypatch, schedule, wait):
    offer_id = offer(schedule=schedule)["offer_id"]
    _later(monkeypatch, wait)

    assert suggestions.list_pending() == []
    with pytest.raises(suggestions.SuggestionExpired):
        suggestions.accept_suggestion(offer_id)
    assert jobs.load_jobs() == []
