"""The commitment wake job against a real per-profile state.db, cron store and reach log: the script gate that
keeps an idle tick free of a model turn, the per-commitment escalation to stuck, the wake job created once on the
first promise, and the read-only `/reach ledger` view."""

import json
import time

import pytest

from gateway import commitments as cm
from gateway import commitments_wake as wake
from gateway import reach_log
from gateway.commitments import Actor, Details, Route, State
from gateway.session_context import clear_session_vars, set_session_vars
from hermes_cli import proactive_cmd
from tests.gateway.reach_harness import PROACTIVE_ON, make_home
from tools import commitment_tool

NOW = time.time()
HOUR = 60 * 60
TELEGRAM = Route(platform="telegram", chat_id="42", chat_type="dm", session_id="s1")
COMPLETE = Details(next_step="send the draft", blocker_what="the API key", blocker_who="owner",
                   evidence="PR #12 merged", reason="plans changed")
ALL_DAY_QUIET = "proactive:\n  enabled: true\n  min_gap_minutes: 0\n  quiet_hours: {start: '00:00', end: '23:59'}\n"
_keys = iter(range(10_000))


@pytest.fixture
def home(tmp_path, monkeypatch):
    path = make_home(tmp_path, "profile")
    monkeypatch.setenv("HERMES_HOME", str(path))
    import hermes_time
    hermes_time.reset_cache()
    reach_log._recovered.clear()
    return path


def promise(home, *, due_at=None, owner_requested=True, route=TELEGRAM, text="Ship the report", now=NOW):
    return cm.promise(home, event_key=f"k{next(_keys)}", profile="main", text=text, owner_requested=owner_requested,
                      due_at=due_at, route=route, now=now).commitment_id


def move(home, commitment_id, to, *, actor=Actor.BOT, now=NOW):
    current = cm.get(home, commitment_id)
    return cm.transition(home, commitment_id, event_key=f"k{next(_keys)}", expected_rev=current.rev, to=to,
                         details=COMPLETE, actor=actor, now=now)


def gate_lines(home, now=NOW):
    return wake.gate(home, now).splitlines()


def wakes(home, now=NOW) -> bool:
    return json.loads(gate_lines(home, now)[-1])["wakeAgent"] is not False


def test_an_empty_ledger_never_wakes_the_model(home):
    assert gate_lines(home) == ['{"wakeAgent": false}']


def test_a_ledger_of_healthy_and_reported_promises_never_wakes_the_model(home):
    promise(home)
    move(home, promise(home, due_at=NOW + HOUR), State.IN_PROGRESS)
    move(home, promise(home, due_at=NOW - HOUR), State.BLOCKED)
    move(home, promise(home, due_at=NOW - HOUR), State.DONE)
    move(home, promise(home, due_at=NOW - HOUR), State.ABANDONED)
    assert not wakes(home)
    assert all(c.checks_since_progress == 0 for c in cm.list_active(home))


def test_an_overdue_promise_wakes_the_model_with_its_id_and_counts_the_check(home):
    late = promise(home, due_at=NOW - HOUR)
    lines = gate_lines(home)
    assert json.loads(lines[-1]) == {"wakeAgent": True}
    assert any(late in line and "Ship the report" in line for line in lines[:-1])
    assert cm.get(home, late).checks_since_progress == 1


def test_wakes_without_progress_turn_the_promise_stuck_and_stop_waking_it(home):
    late = promise(home, due_at=NOW - HOUR)
    for _ in range(cm.STUCK_AFTER_CHECKS):
        assert wakes(home)
    assert cm.get(home, late).stuck(NOW)
    assert not wakes(home)


def test_progress_resets_the_escalation(home):
    late = promise(home, due_at=NOW - HOUR)
    for _ in range(cm.STUCK_AFTER_CHECKS - 1):
        assert wakes(home)
    move(home, late, State.IN_PROGRESS)
    assert not cm.get(home, late).stuck(NOW)
    assert wakes(home)


def test_the_quiet_hours_do_not_stop_a_wake(home):
    (home / "config.yaml").write_text(ALL_DAY_QUIET, encoding="utf-8")
    promise(home, due_at=NOW - HOUR)
    assert wakes(home)


def test_the_commitments_domain_is_a_notify_tier_by_default():
    from gateway.reach_policy import Tier, load_policy
    assert load_policy({}).domain_tiers["commitments"] is Tier.NOTIFY


SCORECARD_OFF = PROACTIVE_ON + "  domain_tiers: {scorecard: 'off'}\n"


def test_the_tick_reporter_does_nothing_for_a_bot_that_never_promised_without_a_scorecard(home):
    (home / "config.yaml").write_text(SCORECARD_OFF, encoding="utf-8")
    assert wake.report_due(home) == 0
    assert not (home / "scripts" / wake.SCRIPT_NAME).exists()


@pytest.fixture
def bound(home):
    tokens = set_session_vars(platform="telegram", chat_id="42", chat_type="dm", session_id="s1", profile="main")
    yield home
    clear_session_vars(tokens)


def wake_jobs():
    from cron.jobs import load_jobs
    return [job for job in load_jobs() if job.get("script") == wake.SCRIPT_NAME]


def test_the_first_promise_creates_one_wake_job_and_later_promises_reuse_it(bound):
    assert wake_jobs() == []
    for text in ("first", "second"):
        made = json.loads(commitment_tool.commitment_tool({"action": "promise", "text": text, "owner_requested": True}))
        assert "id" in made and "follow_up_error" not in made
    jobs = wake_jobs()
    assert len(jobs) == 1
    assert jobs[0]["schedule"]["kind"] == "interval" and jobs[0]["schedule"]["minutes"] == 60
    assert jobs[0]["deliver"] == "local" and jobs[0]["no_agent"] is False
    assert (bound / "scripts" / wake.SCRIPT_NAME).is_file()


def test_a_paused_wake_job_is_left_paused(bound):
    from cron.jobs import pause_job
    wake.ensure_job()
    pause_job(wake_jobs()[0]["id"])
    wake.ensure_job()
    assert [job["state"] for job in wake_jobs()] == ["paused"]


def test_the_cron_runner_executes_the_gate_file_and_reads_its_verdict(bound):
    from cron.scheduler_prompt import _parse_wake_gate
    from cron.scheduler_script import _run_job_script
    wake.ensure_job()
    ok, output = _run_job_script(wake.SCRIPT_NAME)
    assert ok, output
    assert _parse_wake_gate(output) is False
    promise(bound, due_at=time.time() - HOUR)
    ok, output = _run_job_script(wake.SCRIPT_NAME)
    assert ok and _parse_wake_gate(output) is True and "Ship the report" in output


def test_reach_ledger_lists_open_promises_with_their_computed_facts(home):
    late = promise(home, text="Send the invoice", due_at=time.time() - HOUR)
    blocked = promise(home, text="Book the venue")
    move(home, blocked, State.BLOCKED, now=time.time())
    move(home, promise(home, text="Already shipped"), State.DONE)
    text = proactive_cmd.handle_proactive_command("ledger")
    assert "Send the invoice" in text and "Book the venue" in text and "Already shipped" not in text
    late_line = next(line for line in text.splitlines() if late in line)
    assert "open" in late_line and "overdue" in late_line
    assert "the API key" in text and "send the draft" in text
    assert cm.get(home, late).checks_since_progress == 0


def test_reach_ledger_on_a_bot_without_promises_says_so(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    assert proactive_cmd.handle_proactive_command("ledger") == "No open promises."
    assert not (tmp_path / "state.db").exists()
