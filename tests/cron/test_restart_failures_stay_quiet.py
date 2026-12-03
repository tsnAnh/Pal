import pytest

from cron import jobs, scheduler
from cron.scheduler_worker_failure import external_worker_exited_reason

DRAINED = 'gateway was draining; fire stays pending under its run id'
SENT: list[str] = []
DROPPED = 'GatewayClientError: Gateway connection failed; no local fallback'


@pytest.fixture
def sent(tmp_path, monkeypatch):
    SENT.clear()
    monkeypatch.setattr(scheduler, '_deliver_result', lambda job, text, **_: SENT.append(text))
    with jobs.use_cron_store(tmp_path / 'cron'):
        yield


def _raised(job, error):
    before = len(SENT)
    scheduler._deliver_crash_failure(jobs.get_job(job['id']), error, adapters=None, loop=None)
    jobs.mark_job_run(job['id'], False, error)
    return ''.join(SENT[before:])


def _returned(job, error):
    composed = scheduler._compose_run_delivery(
        jobs.get_job(job['id']), success=False, error=error, final_response='', output_file=None)
    jobs.mark_job_run(job['id'], False, error)
    return composed[0]


@pytest.mark.parametrize('fail', [_raised, _returned])
@pytest.mark.parametrize('error', [DRAINED, DROPPED])
def test_a_restart_that_takes_a_recurring_run_is_told_only_when_it_keeps_happening(sent, fail, error):
    job = jobs.create_job('report', 'every 1h', name='digest', deliver='telegram')
    assert [fail(job, error), fail(job, error)] == ['', '']
    assert 'failed' in fail(job, error)


@pytest.mark.parametrize('fail', [_raised, _returned])
def test_a_jobs_own_failure_and_a_lost_one_shot_are_told_at_once(sent, fail):
    recurring = jobs.create_job('report', 'every 1h', name='digest', deliver='telegram')
    assert 'failed' in fail(recurring, 'ValueError: the report has no data')
    died = jobs.create_job('report', 'every 1h', name='worker', deliver='telegram')
    assert 'failed' in fail(died, external_worker_exited_reason(1))
    once = jobs.create_job('remind me', 'in 2h', name='reminder', deliver='telegram')
    assert 'failed' in fail(once, DRAINED)


@pytest.mark.parametrize('fail', [_raised, _returned])
def test_a_run_the_stopping_gateway_cancelled_is_a_restart_failure(sent, fail):
    from types import SimpleNamespace
    from cron.cancellation import CronCancel
    from gateway.session_runtime_workers import stop_authority_work
    admitted = CronCancel()
    stop_authority_work(SimpleNamespace(
        runner=SimpleNamespace(), sessions={}, pending_stops={}, _cron_cancellations={'admission': admitted}))
    assert admitted.is_set()
    error = f"RuntimeError: Cron job 'digest' was stopped: {scheduler.cancel_reason(admitted)}"
    job = jobs.create_job('report', 'every 1h', name='digest', deliver='telegram')
    assert [fail(job, error), fail(job, error)] == ['', '']
    assert 'failed' in fail(job, error)
