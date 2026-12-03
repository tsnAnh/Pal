"""The built-in collectors against a real profile: promises report only what is new since the first look, message
promises never reach the owner, and a routine is reported when it keeps failing or when its question went unanswered."""

import json
import sqlite3

import pytest

from gateway import commitments as cm
from gateway import commitments_capture as capture
from gateway.commitments import Actor, Details, Route, State
from gateway.initiative.collectors import promises, registry, routines
from tests.gateway.initiative.harness import BASE, HOUR
from tests.gateway.reach_harness import make_home

TELEGRAM = Route(platform="telegram", chat_id="42", chat_type="dm", session_id="s1")
_keys = iter(range(10_000))


@pytest.fixture
def home(tmp_path, monkeypatch):
    path = make_home(tmp_path, "profile")
    monkeypatch.setenv("HERMES_HOME", str(path))
    return path


def promise(home, text, *, due_at=None, now=BASE):
    return cm.promise(home, event_key=f"k{next(_keys)}", profile="main", text=text, owner_requested=True,
                      due_at=due_at, route=TELEGRAM, now=now).commitment_id


def test_the_registry_lists_the_built_in_collectors():
    assert {"promises", "routines"} <= set(registry())


def test_promises_baseline_what_already_exists_and_report_only_what_comes_after(home):
    promise(home, "old report", due_at=BASE - HOUR, now=BASE - 3 * HOUR)
    collector = promises.COLLECTOR
    first = collector.collect(home, None, BASE)
    assert first.signals == ()
    quiet = collector.collect(home, first.cursor, BASE + 60)
    assert quiet.signals == ()
    promise(home, "new report", due_at=BASE + 61 - HOUR, now=BASE)
    found = collector.collect(home, quiet.cursor, BASE + 120)
    assert len(found.signals) == 1 and "new report" in found.signals[0].text and found.signals[0].trusted
    again = collector.collect(home, found.cursor, BASE + 180)
    assert again.signals == ()


def test_message_promises_never_reach_reports_and_close_silently_after_a_day(home):
    cm.promise(home, event_key="m1", profile="main", text="Message to @other", owner_requested=False, due_at=BASE - HOUR,
               route=TELEGRAM, now=BASE - 2 * HOUR, subject="message:proc_1")
    from gateway import commitments_wake as wake
    assert wake.pending_reports(home, BASE) == []
    assert [c.promise for c in cm.list_active(home, with_auto_messages=False)] == []
    assert capture.settle_stale_messages(home, BASE) == 0
    assert capture.settle_stale_messages(home, BASE + capture.MESSAGE_PROMISE_TTL_SECONDS) == 1
    closed = cm.list_active(home)
    assert closed == [] and wake.pending_reports(home, BASE + 2 * capture.MESSAGE_PROMISE_TTL_SECONDS) == []


def write_job(home, **fields):
    job = {"id": "j1", "name": "Mail check", "enabled": True, "state": "scheduled", "schedule": {"kind": "interval"},
           "failure_streak": 0, **fields}
    path = home / "cron" / "jobs.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"jobs": [job], "updated_at": "2026-01-01T00:00:00+00:00"}))


def test_a_routine_that_keeps_failing_is_reported_once_per_step(home):
    write_job(home)
    collector = routines.COLLECTOR
    assert collector.available(home)
    first = collector.collect(home, None, BASE)
    assert first.signals == ()
    write_job(home, failure_streak=2)
    assert collector.collect(home, first.cursor, BASE + 600).signals == ()
    write_job(home, failure_streak=3, last_failure={"at": int(BASE), "detail": "auth expired"})
    found = collector.collect(home, first.cursor, BASE + 1200)
    assert len(found.signals) == 1 and "auth expired" in found.signals[0].text and not found.signals[0].trusted
    assert collector.collect(home, found.cursor, BASE + 1800).signals == ()
    write_job(home, failure_streak=10, last_failure={"at": int(BASE) + 5, "detail": "still"})
    assert len(collector.collect(home, found.cursor, BASE + 2400).signals) == 1


def test_a_routine_that_already_failed_at_the_first_look_is_not_news(home):
    write_job(home, failure_streak=12)
    assert routines.COLLECTOR.collect(home, None, BASE).signals == ()


def test_only_a_closing_question_that_asks_for_a_decision_counts():
    assert routines.asks_for_decision("Done.\nShould I send the reply?") == "Should I send the reply?"
    assert routines.asks_for_decision("Xong.\nAnh có muốn em gửi luôn không?") == "Anh có muốn em gửi luôn không?"
    assert routines.asks_for_decision("Done.\nWhat a day?") is None
    assert routines.asks_for_decision("Should I send it?\nAll finished.") is None
