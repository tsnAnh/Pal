import asyncio
import json
import time
from types import SimpleNamespace

import pytest

from gateway import commitments as cm
from gateway import commitments_wake as wake
from gateway import reach
from gateway.config import Platform
from gateway.initiative.collectors import registry
from gateway.reach_presence import ClientKind
from gateway.session_cron import bind_owner, unbind_owner
from session_rules.turns import repair_message_sequence
from tests.fixtures.storage_read import transcript_rows
from tests.gateway.reach_harness import (
    FakeAppTransport, FakeRunner, attach, make_authority, offer_item, rows, run_with_owner,
)
from tests.gateway.test_commitments_wake import (
    ALL_DAY_QUIET, HOUR, SCORECARD_OFF, move, promise, wake_jobs, wakes,
)
from tests.gateway.test_commitments_wake import home as home_fixture
from tests.gateway.test_session_end_delegations import _local

home = home_fixture
TYPED = "what is on the list today?"
SLACK_THREAD = cm.Route(platform="slack", chat_id="C0FAKE0001", thread_id="1700000000.000100", chat_type="group",
                        session_id="slack-session")


def every_reportable_promise(home, route):
    now = time.time()
    move(home, promise(home, route=route, text="done one", now=now), cm.State.DONE, now=now)
    move(home, promise(home, route=route, text="blocked one", now=now), cm.State.BLOCKED, now=now)
    late = promise(home, route=route, text="late one", due_at=now - HOUR, now=now)
    move(home, promise(home, route=route, text="stale one", now=now), cm.State.IN_PROGRESS,
         now=now - cm.STUCK_AFTER_SECONDS - 1)
    move(home, promise(home, route=route, text="dropped one", now=now), cm.State.ABANDONED, now=now)
    return late


async def tick(home):
    await asyncio.to_thread(wake.report_due, home)
    await asyncio.sleep(0)
    others = [task for task in asyncio.all_tasks() if task is not asyncio.current_task()
              and task.get_coro().__name__ == "offer"]
    await asyncio.gather(*others)


def test_promises_from_a_slack_thread_send_nothing_and_an_overdue_one_still_wakes(home):
    (home / "config.yaml").write_text(SCORECARD_OFF, encoding="utf-8")
    wake.write_gate_script(home)
    slack_home = SimpleNamespace(chat_id="C0FAKEHOME", thread_id=None, user_id=None, scope_id=None)
    runner = FakeRunner(platforms={Platform.SLACK: SimpleNamespace(enabled=True, home_channel=slack_home)},
                        adapters={Platform.SLACK: object()})
    authority = make_authority(home, runner)
    phone = FakeAppTransport(home, "Phone", kind=ClientKind.IOS)
    late = every_reportable_promise(home, SLACK_THREAD)

    async def scenario():
        attach(authority, phone, "t-phone")
        await tick(home)

    run_with_owner(authority, scenario)
    assert runner.sent == [] and phone.frames == [] and rows(home) == []
    lines = wake.gate(home, time.time()).splitlines()
    assert json.loads(lines[-1]) == {"wakeAgent": True}
    [line] = [line for line in lines if late in line]
    assert "slack" in line and SLACK_THREAD.chat_id in line and SLACK_THREAD.thread_id in line


@pytest.mark.asyncio
async def test_promises_from_a_pal_chat_add_no_row_and_leave_the_next_message_as_typed(tmp_path, monkeypatch):
    runner, authority, ref, _actor = await _local(tmp_path, monkeypatch)
    home = authority.persistence.scope.profile_dir
    (home / "config.yaml").write_text(SCORECARD_OFF, encoding="utf-8")
    wake.write_gate_script(home)
    source = authority.sessions[ref.session_id].source
    target = runner.session_store.lookup_by_session_key(authority.sessions[ref.session_id].route).session_id
    before = transcript_rows(authority.persistence, target)
    every_reportable_promise(home, cm.Route(platform="local", chat_id=source.chat_id, chat_type=source.chat_type,
                                            session_id=ref.session_id))
    bind_owner(authority)
    try:
        await tick(home)
        await authority._drain(ref)
    finally:
        unbind_owner(authority)
    after = transcript_rows(authority.persistence, target)
    assert after == before
    history = [dict(row) for row in after] + [{"role": "user", "content": TYPED}]
    repair_message_sequence(None, history)
    assert history[-1]["content"] == TYPED
    assert wakes(home, time.time())


def test_an_alert_deferred_before_promise_notes_were_retired_is_never_sent(home):
    (home / "config.yaml").write_text(ALL_DAY_QUIET, encoding="utf-8")
    authority = make_authority(home)
    desktop = FakeAppTransport(home, "Desktop")

    async def scenario():
        attach(authority, desktop, "t-desktop")
        await reach.offer(home, offer_item("commit:cm_x:blocked:2", domain="commitments", title="Blocked: x"))
        (home / "config.yaml").write_text(SCORECARD_OFF, encoding="utf-8")
        from gateway import reach_log
        conn = reach_log._connect(home)
        conn.execute("UPDATE reach_offers SET not_before = ?", (time.time() - 1,))
        conn.commit()
        conn.close()
        await reach.drain_deferred(home, ack_timeout=0.3)

    run_with_owner(authority, scenario)
    assert desktop.frames == []
    assert [(row["status"], row["reason"]) for row in rows(home)] == [("suppressed", "retired")]


def test_an_existing_wake_job_stops_being_told_that_the_owner_hears_without_a_message(home):
    from cron.jobs import create_job, pause_job
    old = ("The promises listed above are past due. Your owner hears about finished, blocked, overdue and stuck "
           "promises without a message from you, so end with a one-line note for the log.")
    pause_job(create_job(prompt=old, schedule=wake.SCHEDULE, name=wake.JOB_NAME, script=wake.SCRIPT_NAME,
                         deliver="local")["id"])
    wake.ensure_job()
    [job] = wake_jobs()
    assert job["prompt"] == wake.WAKE_PROMPT and job["state"] == "paused"


def test_no_initiative_collector_brings_promises_back(home):
    assert "promises" not in registry()
