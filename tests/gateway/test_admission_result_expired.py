import time

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway.session_api_turn import _settled_api_result, observe_api_turn
from gateway.session_authority import admission_row
from gateway.session_contract import SessionRef
from persistence.authority.vocabulary import RETRY_HORIZON_S
from persistence.core.errors import AuthorityRefusal
from tests.fixtures.storage_seed import seed_session

PAST_THE_HORIZON = RETRY_HORIZON_S + 3600.0
ANSWER = {'result': {'final_response': 'ANSWER', 'completed': True}, 'usage': {'input_tokens': 3}}


def _settle(owner, sid, request_id):
    owner.persistence.admissions.admit(epoch=owner.epoch, principal_id='api', session_id=sid, request_id=request_id,
                                       payload={'text': request_id})
    row = admission_row(owner.persistence.admissions.claim(epoch=owner.epoch, session_id=sid))
    owner.persistence.admissions.settle(epoch=owner.epoch, admission_id=row['admission_id'], generation=row['generation'],
                                        outcome='completed', result=ANSWER)
    return row['admission_id']


@pytest.fixture
def after_the_horizon(monkeypatch):
    real = time.time
    offset = {'seconds': 0.0}
    monkeypatch.setattr(time, 'time', lambda: real() + offset['seconds'])

    def expire(owner):
        offset['seconds'] = PAST_THE_HORIZON
        return owner.persistence.admissions.prune_settled_results()
    return expire


def test_a_retry_inside_the_horizon_gets_the_settled_result(owner):
    seed_session(owner.persistence, 'live', 'api_server')
    admission_id = _settle(owner, 'live', 'r1')
    owner.persistence.admissions.prune_settled_results(now=time.time() + RETRY_HORIZON_S - 3600.0)
    assert _settled_api_result(owner, admission_id) == (ANSWER['result'], ANSWER['usage'])


def test_a_retry_after_the_horizon_is_refused_as_expired_never_as_unknown_or_run_again(owner, after_the_horizon):
    seed_session(owner.persistence, 'live', 'api_server')
    admission_id = _settle(owner, 'live', 'r1')
    assert after_the_horizon(owner).pruned == 1
    with pytest.raises(AuthorityRefusal) as refused:
        _settled_api_result(owner, admission_id)
    assert refused.value.reason == 'result_expired'
    replay, created = owner.persistence.admissions.admit(epoch=owner.epoch, principal_id='api', session_id='live',
                                                         request_id='r1', payload={'text': 'r1'})
    assert (replay.admission_id, replay.status, created) == (admission_id, 'terminal', False)
    assert [row.admission_id for row in owner.persistence.admissions.list(session_id='live', pending_only=False)] == [admission_id]


@pytest.mark.asyncio
async def test_observing_the_expired_retry_raises_the_expired_refusal(owner, after_the_horizon):
    seed_session(owner.persistence, 'live', 'api_server')
    admission_id = _settle(owner, 'live', 'r1')
    after_the_horizon(owner)
    row = admission_row(owner.persistence.admissions.get(admission_id=admission_id))
    with pytest.raises(AuthorityRefusal) as refused:
        await observe_api_turn((owner, SessionRef(owner.profile_id, 'live'), row))
    assert refused.value.reason == 'result_expired'


def test_a_terminal_row_that_never_had_a_result_inside_the_horizon_is_still_unknown(owner):
    seed_session(owner.persistence, 'live', 'api_server')
    owner.persistence.admissions.admit(epoch=owner.epoch, principal_id='api', session_id='live', request_id='r1', payload={'text': 'r1'})
    row = admission_row(owner.persistence.admissions.claim(epoch=owner.epoch, session_id='live'))
    owner.persistence.admissions.settle(epoch=owner.epoch, admission_id=row['admission_id'], generation=row['generation'],
                                        outcome='failed')
    with pytest.raises(AuthorityRefusal) as refused:
        _settled_api_result(owner, row['admission_id'])
    assert refused.value.reason == 'unknown_execution'


def test_an_interrupted_row_reads_as_interrupted_until_its_result_could_have_expired(owner, after_the_horizon):
    seed_session(owner.persistence, 'live', 'api_server')
    owner.persistence.admissions.admit(epoch=owner.epoch, principal_id='api', session_id='live', request_id='r1', payload={'text': 'r1'})
    row = admission_row(owner.persistence.admissions.claim(epoch=owner.epoch, session_id='live'))
    owner.persistence.admissions.settle(epoch=owner.epoch, admission_id=row['admission_id'], generation=row['generation'],
                                        outcome='interrupted')
    assert _settled_api_result(owner, row['admission_id'])[0]['interrupted'] is True
    after_the_horizon(owner)
    with pytest.raises(AuthorityRefusal) as refused:
        _settled_api_result(owner, row['admission_id'])
    assert refused.value.reason == 'result_expired'


@pytest.mark.asyncio
async def test_a_run_poll_after_the_horizon_is_gone_while_its_replay_is_still_accepted(api, owner, monkeypatch, after_the_horizon):
    from gateway.platforms import api_server_runs

    async def no_execution(*args, **kwargs):
        pass
    monkeypatch.setattr(api_server_runs, '_execute_run', no_execution)
    app = web.Application()
    app.router.add_post('/v1/runs', api._handle_runs)
    app.router.add_get('/v1/runs/{run_id}', api._handle_get_run)
    headers = {'Idempotency-Key': 'expiry-key'}
    async with TestClient(TestServer(app)) as client:
        accepted = await client.post('/v1/runs', json={'input': 'hi', 'model': 'hermes-agent'}, headers=headers)
        assert accepted.status == 202, await accepted.text()
        run_id = (await accepted.json())['run_id']
        queued = await (await client.get(f'/v1/runs/{run_id}')).json()
        claimed = owner.persistence.admissions.claim(epoch=owner.epoch, session_id=queued['session_id'])
        owner.persistence.admissions.settle(epoch=owner.epoch, admission_id=queued['admission_id'],
                                            generation=claimed.generation, outcome='completed', result=ANSWER)
        inside = await client.get(f'/v1/runs/{run_id}')
        assert inside.status == 200
        assert (await inside.json())['output'] == 'ANSWER'
        after_the_horizon(owner)
        poll = await client.get(f'/v1/runs/{run_id}')
        assert poll.status == 410
        assert (await poll.json())['error']['code'] == 'result_expired'
        replay = await client.post('/v1/runs', json={'input': 'hi', 'model': 'hermes-agent'}, headers=headers)
        assert replay.status == 202
        assert (await replay.json())['run_id'] == run_id
    assert len(owner.persistence.admissions.list(session_id=queued['session_id'], pending_only=False)) == 1


def test_a_late_reader_of_the_result_is_refused_as_expired_but_a_cancelled_row_is_just_resultless(owner, after_the_horizon):
    from gateway.session_results import admission_result_or_expired
    seed_session(owner.persistence, 'live', 'api_server')
    admission_id = _settle(owner, 'live', 'r1')
    assert admission_result_or_expired(owner.persistence, admission_id, 'completed')['result'] == ANSWER['result']
    cancelled, _ = owner.persistence.admissions.admit(epoch=owner.epoch, principal_id='api', session_id='live',
                                                      request_id='r2', payload={'text': 'r2'})
    owner.persistence.admissions.cancel(epoch=owner.epoch, admission_id=cancelled.admission_id)
    after_the_horizon(owner)
    with pytest.raises(AuthorityRefusal) as refused:
        admission_result_or_expired(owner.persistence, admission_id, 'completed')
    assert refused.value.reason == 'result_expired'
    assert admission_result_or_expired(owner.persistence, cancelled.admission_id, 'cancelled') is None


def test_a_cron_status_poll_after_the_horizon_is_refused_as_expired_not_reported_as_a_failed_run(owner, after_the_horizon):
    from gateway.session_cron import _read_admission
    seed_session(owner.persistence, 'live', 'api_server')
    admission_id = _settle(owner, 'live', 'r1')
    assert _read_admission(owner.persistence, admission_id, True)[1]['result'] == ANSWER['result']
    after_the_horizon(owner)
    with pytest.raises(AuthorityRefusal) as refused:
        _read_admission(owner.persistence, admission_id, True)
    assert refused.value.reason == 'result_expired'
