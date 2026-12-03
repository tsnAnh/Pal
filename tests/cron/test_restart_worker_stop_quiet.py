"""A restart-safe worker that dies while its gateway stops is a restart failure, not a chat alert."""

import os
import sys

import pytest

from cron.scheduler_authority import INTERRUPTED_BY_RESTART

WORKER = """
import json, os, sys, time
from pathlib import Path
import cron.executions as executions
args = sys.argv
payload = Path(args[args.index("--external-worker-file") + 1])
ack = Path(args[args.index("--ack-file") + 1])
eid = json.loads(payload.read_text())["job"]["execution_id"]
assert executions.adopt_claimed_execution(eid)
ack.write_text(json.dumps({"pid": os.getpid(), "execution_id": eid}))
time.sleep(1)
os._exit(1)
"""


class _Authority:
    def __init__(self, refusal):
        self.refusal = refusal

    def gate_refusal(self):
        return self.refusal


class _OpenLoop:
    def is_closed(self):
        return False


@pytest.fixture
def fire(tmp_path, monkeypatch):
    from cron import executions, scheduler
    from cron.jobs import claim_job_for_fire, create_job, get_job, use_cron_store
    from tools.process_registry import GatewayChildDispatch

    home = tmp_path / "profile"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setattr(executions, "EXECUTIONS_FILE", home / "cron" / "executions.db")
    monkeypatch.setattr(scheduler, "load_config_readonly", dict)
    told = []
    monkeypatch.setattr(scheduler, "_deliver_result", lambda *a, **k: told.append(True))
    worker = tmp_path / "worker.py"
    worker.write_text(WORKER, encoding="utf-8")
    monkeypatch.setattr(
        "tools.process_registry.restart_safe_gateway_child_argv",
        lambda command, **_: GatewayChildDispatch(
            "degraded", [sys.executable, str(worker), *command[command.index("--external-worker-file"):]]),
    )

    def run(schedule, *, stopping_home=None):
        from gateway import session_cron
        if stopping_home is not None:
            monkeypatch.setitem(
                session_cron._owners, stopping_home.resolve(),
                (os.getpid(), _Authority(object()), _OpenLoop()))
        with use_cron_store(home):
            job = create_job(prompt="Reply OK", schedule=schedule, deliver="telegram")
            claimed = claim_job_for_fire(job["id"], manual=True, return_job=True)
            claimed["execution_id"] = executions.create_execution(job["id"], source="builtin")["id"]
            assert scheduler.run_one_job(claimed)
            return get_job(job["id"]), executions.get_execution(claimed["execution_id"]), len(told)

    return home, tmp_path, run


def test_a_worker_lost_while_its_gateway_stops_is_not_told_and_the_job_stays_scheduled(fire):
    home, _, run = fire
    job, row, told = run("every 1h", stopping_home=home)
    assert told == 0
    assert row["status"] == "unknown"
    assert "the gateway was stopping" in row["error"]
    assert job["enabled"] and job["next_run_at"] and job["fire_claim"] is None


@pytest.mark.parametrize("case", ["no_stop", "another_profile_stopping", "one_shot"])
def test_a_worker_lost_with_no_stop_in_progress_or_a_one_shot_is_told_at_once(fire, case):
    home, tmp_path, run = fire
    other = tmp_path / "other"
    other.mkdir()
    _, _, told = run(
        "in 2h" if case == "one_shot" else "every 1h",
        stopping_home={"no_stop": None, "another_profile_stopping": other, "one_shot": home}[case])
    assert told == 1


def test_a_run_the_gateway_restart_interrupted_is_a_restart_failure():
    from cron.scheduler_worker_failure import restart_took_the_run
    recurring = {"schedule": {"kind": "interval"}, "failure_streak": 0}
    assert restart_took_the_run(recurring, f"interrupted: {INTERRUPTED_BY_RESTART} (run abc)")
    assert not restart_took_the_run(dict(recurring, failure_streak=2), INTERRUPTED_BY_RESTART)
    assert not restart_took_the_run({"schedule": {"kind": "once"}}, INTERRUPTED_BY_RESTART)
