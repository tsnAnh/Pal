"""A job held because a fire's outcome is unknown converges on its own.

Regression for faker-kit babysit jobs left paused ("Cron execution unverified ... Gateway
connection failed") during a webhook burst. A run that provably never reached the owner is a
failed run, never a hold; a hold lifts once every fire that caused it is verified settled; one
still unknown past its bound stays held and tells the owner once.
"""
from contextlib import asynccontextmanager
import json

from cron import executions, jobs, scheduler, scheduler_authority
from hermes_cli import gateway_client
from hermes_constants import get_hermes_home


def _owner_answers(monkeypatch, answer):
    calls = []

    class Peer:
        async def rpc(self, method, **params):
            calls.append((method, params.get('request_id')))
            return answer(method, params.get('request_id'))

    @asynccontextmanager
    async def connected():
        yield Peer()
    monkeypatch.setattr(gateway_client, 'connect_gateway', connected)
    return calls


def _unknown_fire(monkeypatch, job, fire):
    journal = scheduler_authority.journal_path(job['id'], fire)

    def run_job(job, **kwargs):
        journal.parent.mkdir(parents=True, exist_ok=True)
        journal.write_text(json.dumps({'params': {'job_id': job['id'], 'request_id': fire,
                                                  'extra_prompt': None}, 'receipt': None}))
        raise scheduler_authority.CronExecutionUnknown('Cron execution unverified: observer dropped')
    monkeypatch.setattr(scheduler, 'run_job', run_job)
    assert scheduler._run_one_job_body(dict(jobs.get_job(job['id']), execution_id=fire)) is False
    assert jobs.get_job(job['id'])['state'] == 'paused'
    return journal


def _terminal(job):
    return {'status': 'terminal', 'job': job, 'result': [True, 'document', 'answer', None]}


def test_run_that_never_reached_the_owner_fails_instead_of_pausing(tmp_path, monkeypatch):
    """The journal could not be written, so nothing was ever sent: there is no unknown outcome."""
    calls = _owner_answers(monkeypatch, lambda method, request: {'session_id': 's', 'admission_id': 'a'})
    with jobs.use_cron_store(tmp_path / 'cron'):
        job = jobs.create_job(prompt='report', schedule='every 1h', deliver='local')
        fire = executions.create_execution(job['id'], source='test')['id']
        (get_hermes_home() / 'cron').mkdir(parents=True, exist_ok=True)
        (get_hermes_home() / 'cron' / 'admissions').write_text('not a directory')
        scheduler._run_one_job_body(dict(jobs.get_job(job['id']), execution_id=fire))
        saved = jobs.get_job(job['id'])
        assert saved['state'] != 'paused' and saved['enabled'] is True
        assert calls == []
        assert executions.get_execution(fire)['status'] == 'failed'


def test_gateway_unreachable_before_any_send_fails_instead_of_pausing(tmp_path, monkeypatch):
    @asynccontextmanager
    async def refused():
        raise gateway_client.GatewayClientError('Gateway connection failed; no local fallback')
        yield
    monkeypatch.setattr(gateway_client, 'connect_gateway', refused)
    with jobs.use_cron_store(tmp_path / 'cron'):
        job = jobs.create_job(prompt='report', schedule='every 1h', deliver='local')
        fire = executions.create_execution(job['id'], source='test')['id']
        scheduler._run_one_job_body(dict(jobs.get_job(job['id']), execution_id=fire))
        assert jobs.get_job(job['id'])['state'] != 'paused'
        assert executions.get_execution(fire)['status'] == 'failed'


def test_hold_lifts_only_when_every_unknown_fire_is_settled(tmp_path, monkeypatch):
    """Two fires of one job lost their observer. The first verified settlement must not resume a
    schedule whose other fire may still be running."""
    with jobs.use_cron_store(tmp_path / 'cron'):
        job = jobs.create_job(prompt='report', schedule='every 1h', deliver='local')
        first = executions.create_execution(job['id'], source='test')['id']
        _unknown_fire(monkeypatch, job, first)
        second = executions.create_execution(job['id'], source='test')['id']
        _unknown_fire(monkeypatch, job, second)

        _owner_answers(monkeypatch, lambda method, request: _terminal(job) if request == second
                       else {'status': 'started', 'result': None})
        scheduler_authority.reconcile_pending()
        held = jobs.get_job(job['id'])
        assert held['state'] == 'paused' and held['paused_reason'].startswith('Cron execution unverified')
        assert executions.get_execution(second)['status'] == 'completed'

        _owner_answers(monkeypatch, lambda method, request: _terminal(job))
        scheduler_authority.reconcile_pending()
        released = jobs.get_job(job['id'])
        assert (released['state'], released['enabled'], released['paused_reason']) == ('scheduled', True, None)
        assert executions.get_execution(first)['status'] == 'completed'


def test_hold_with_nothing_left_to_settle_resumes_but_an_operator_pause_stays(tmp_path):
    with jobs.use_cron_store(tmp_path / 'cron'):
        orphan = jobs.create_job(prompt='report', schedule='every 1h', deliver='local')
        jobs.pause_job(orphan['id'], reason='Cron execution unverified; reconcile /x/y.json: Gateway connection failed')
        operator = jobs.create_job(prompt='report', schedule='every 1h', deliver='local')
        jobs.pause_job(operator['id'], reason='operator hold')
        scheduler_authority.reconcile_pending()
        assert jobs.get_job(orphan['id'])['state'] == 'scheduled'
        assert jobs.get_job(operator['id'])['paused_reason'] == 'operator hold'


def test_fire_the_owner_never_admitted_resumes_without_a_second_fire(tmp_path, monkeypatch):
    with jobs.use_cron_store(tmp_path / 'cron'):
        job = jobs.create_job(prompt='report', schedule='every 1h', deliver='local')
        fire = executions.create_execution(job['id'], source='test')['id']
        journal = _unknown_fire(monkeypatch, job, fire)
        record = json.loads(journal.read_text())
        record['deferred'] = {'since': '2000-01-01T00:00:00+00:00'}
        journal.write_text(json.dumps(record))
        calls = _owner_answers(monkeypatch, lambda method, request: {'status': 'missing', 'result': None})
        scheduler_authority.reconcile_pending()
        assert [method for method, _ in calls] == ['cron.recover']
        saved = jobs.get_job(job['id'])
        assert saved['state'] == 'scheduled' and saved['enabled'] is True
        assert executions.get_execution(fire)['status'] == 'failed'
        assert not journal.exists()


def test_fire_still_unknown_past_its_bound_stays_held_and_notifies_once(tmp_path, monkeypatch):
    notices = []
    monkeypatch.setattr(scheduler, '_deliver_crash_failure',
                        lambda job, text, **kwargs: notices.append((job['id'], text)) or (None, 'delivered'))
    with jobs.use_cron_store(tmp_path / 'cron'):
        job = jobs.create_job(prompt='report', schedule='every 1h', deliver='local')
        fire = executions.create_execution(job['id'], source='test')['id']
        _unknown_fire(monkeypatch, job, fire)
        _owner_answers(monkeypatch, lambda method, request: {'status': 'unknown', 'result': None})

        scheduler_authority.reconcile_pending()
        assert notices == []

        monkeypatch.setattr(scheduler_authority, 'UNKNOWN_NOTICE_SECONDS', 0, raising=False)
        scheduler_authority.reconcile_pending()
        scheduler_authority.reconcile_pending()
        assert jobs.get_job(job['id'])['state'] == 'paused'
        assert [job_id for job_id, _ in notices] == [job['id']]
        assert 'unknown' in notices[0][1]
