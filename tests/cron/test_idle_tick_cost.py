from datetime import timedelta

import pytest

from cron import executions, jobs
from cron.occurrences import scheduled_instant
from hermes_time import now


@pytest.fixture
def temp_home(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    monkeypatch.setattr(executions, "EXECUTIONS_FILE", tmp_path / "cron" / "executions.db")
    return tmp_path


@pytest.fixture
def ledger_reads(temp_home, monkeypatch):
    reads = []
    transaction = executions._transaction
    monkeypatch.setattr(executions, "_transaction", lambda: reads.append(1) or transaction())
    return reads


def _due_job(name="due"):
    job = jobs.create_job(prompt="x", schedule="every 4h", name=name)
    stored = jobs.load_jobs()
    for record in stored:
        if record["id"] == job["id"]:
            record["next_run_at"] = (now() - timedelta(minutes=1)).isoformat()
    jobs.save_jobs(stored)
    return job["id"]


def test_scan_of_a_future_job_does_not_open_the_executions_ledger(ledger_reads):
    jobs.create_job(prompt="x", schedule="every 4h", name="later")

    assert jobs.get_due_jobs() == []
    assert ledger_reads == []


def test_scan_without_a_completed_one_shot_does_not_load_the_config(temp_home, monkeypatch):
    jobs.create_job(prompt="x", schedule="every 4h", name="later")
    loads = []
    from hermes_cli import config

    load_config = config.load_config
    monkeypatch.setattr(config, "load_config", lambda *a, **kw: loads.append(1) or load_config(*a, **kw))

    jobs.get_due_jobs()

    assert loads == []


def test_due_slot_is_found_by_the_scan_and_not_again_once_completed(ledger_reads):
    job_id = _due_job()
    slot = jobs.get_job(job_id)["next_run_at"]

    assert [job["id"] for job in jobs.get_due_jobs()] == [job_id]
    assert ledger_reads

    jobs.save_jobs([{**record, "next_run_at": slot} for record in jobs.load_jobs()])
    attempt = executions.create_execution(job_id, source="test", scheduled_instant=scheduled_instant(slot))
    executions.finish_execution(attempt["id"], success=True)

    assert jobs.get_due_jobs() == []
