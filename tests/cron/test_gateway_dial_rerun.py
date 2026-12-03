"""A fire whose dial to the gateway failed before anything was admitted is run again quietly.

Nothing reached the gateway, so nothing executed and nothing was spent: it joins the ladder of
``cron.unreachable_retry``, which holds its failure notice while a re-run is pending. A failure
after the fire was handed over stays an unknown outcome, and a bad gateway address stays a failure.
"""
import socket

import pytest

from cron import jobs
from cron import unreachable_retry as ur
from cron.scheduler_authority import CronExecutionUnknown, run_canonical_job


@pytest.fixture
def store(tmp_path, monkeypatch):
    with jobs.use_cron_store(tmp_path / 'cron'):
        yield


def _closed_port():
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        return probe.getsockname()[1]


def _fire(url, monkeypatch):
    monkeypatch.setenv('HERMES_TUI_GATEWAY_URL', url)
    job = jobs.create_job('report', 'every 24h', name='digest', deliver='telegram')
    fired = dict(jobs.get_job(job['id']))
    return job, fired, run_canonical_job(fired, execution_id='fire')


def test_a_dial_that_never_connected_is_rerun_with_its_notice_held(store, monkeypatch):
    job, fired, (success, _output, _answer, error) = _fire(f'ws://127.0.0.1:{_closed_port()}/api/ws', monkeypatch)
    assert success is False and 'Gateway connection failed' in error
    assert fired.get('_model_unreachable') is True
    assert ur.will_retry(fired)
    assert jobs.mark_job_run(job['id'], False, error, model_unreachable=True)
    parked = jobs.get_job(job['id'])
    assert parked[ur.STATE_KEY]['attempt'] == 1 and parked['next_run_at'] == parked[ur.STATE_KEY]['at']


def test_a_bad_gateway_address_is_a_failure_not_a_rerun(store, monkeypatch):
    _job, fired, (success, _output, _answer, error) = _fire('http://not-a-websocket', monkeypatch)
    assert success is False and 'Invalid explicit gateway WebSocket URL' in error
    assert '_model_unreachable' not in fired


def test_a_fire_the_gateway_may_have_admitted_is_never_rerun(store, monkeypatch):
    from contextlib import asynccontextmanager
    from hermes_cli import gateway_client

    class Peer:
        async def rpc(self, method, **params):
            raise gateway_client.GatewayClientError('Gateway connection failed; no local fallback')

    @asynccontextmanager
    async def connected():
        yield Peer()

    monkeypatch.setattr(gateway_client, 'connect_gateway', connected)
    fired = {'id': 'job'}
    with pytest.raises(CronExecutionUnknown):
        run_canonical_job(fired, execution_id='fire')
    assert '_model_unreachable' not in fired
