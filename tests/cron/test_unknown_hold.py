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
    def refuse_submit(method, request):
        if method == 'cron.submit':
            raise gateway_client.GatewayNotSent(gateway_client.NOT_SENT)
        return {'status': 'missing', 'result': None}
    _owner_answers(monkeypatch, refuse_submit)
    with jobs.use_cron_store(tmp_path / 'cron'):
        job = jobs.create_job(prompt='report', schedule='every 1h', deliver='local')
        fire = executions.create_execution(job['id'], source='test')['id']
        scheduler._run_one_job_body(dict(jobs.get_job(job['id']), execution_id=fire))
        saved = jobs.get_job(job['id'])
        assert saved['state'] != 'paused' and saved['enabled'] is True
        journal = scheduler_authority.journal_path(job['id'], fire)
        assert json.loads(journal.read_text())['deferred']['reason'] == scheduler_authority.CONNECTION_LOST_REASON

        calls = _owner_answers(monkeypatch, lambda method, request: {'status': 'missing', 'result': None}
                               if method == 'cron.recover' else {'session_id': 's', 'admission_id': 'a'})
        scheduler_authority.reconcile_pending()
        assert calls == [('cron.recover', fire), ('cron.submit', fire)]
        assert json.loads(journal.read_text())['receipt'] == {'session_id': 's', 'admission_id': 'a'}
        assert jobs.get_job(job['id'])['state'] != 'paused'


def test_hold_lifts_only_when_every_unknown_fire_is_settled(tmp_path, monkeypatch):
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


def test_a_tick_with_no_held_job_reads_no_execution_ledger(tmp_path, monkeypatch):
    with jobs.use_cron_store(tmp_path / 'cron'):
        jobs.create_job(prompt='report', schedule='every 1h', deliver='local')
        operator = jobs.create_job(prompt='report', schedule='every 1h', deliver='local')
        jobs.pause_job(operator['id'], reason='operator hold')
        ledger_reads = []
        monkeypatch.setattr(executions, 'latest_executions', lambda ids: ledger_reads.append(ids) or {})
        monkeypatch.setattr(executions, 'live_executions', lambda ids: ledger_reads.append(ids) or {})

        scheduler_authority.settle_unknown_holds()

        assert ledger_reads == []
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


def test_hold_stays_while_any_admission_journal_is_unreadable(tmp_path, monkeypatch):
    with jobs.use_cron_store(tmp_path / 'cron'):
        job = jobs.create_job(prompt='report', schedule='every 1h', deliver='local')
        fire = executions.create_execution(job['id'], source='test')['id']
        journal = _unknown_fire(monkeypatch, job, fire)
        journal.write_text('{"params": {"job_id"')
        _owner_answers(monkeypatch, lambda method, request: {'status': 'started', 'result': None})
        scheduler_authority.reconcile_pending()
        assert jobs.get_job(job['id'])['state'] == 'paused'
