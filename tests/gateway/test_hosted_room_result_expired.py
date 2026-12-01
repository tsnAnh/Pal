"""A hosted room member reading a result pruned past the retry horizon gets result_expired, never a crash or a re-run."""
import time

import pytest

from gateway.session_hosted_rpc import HostedRoomAuthorityRPC
from persistence.authority.vocabulary import RETRY_HORIZON_S
from persistence.core.errors import AuthorityRefusal
from persistence.gateway.hosted_rooms import HostedTaskIdentity

COORDS = dict(profile='default', source='bot_room')


@pytest.fixture
def room(hosted_owner, monkeypatch):
    authority, loop, principal, _ = hosted_owner
    rpc = HostedRoomAuthorityRPC(authority, loop, room_id='room', member_id='member', profile='default',
                                 principal=principal, authorize=lambda *args: True)
    sid = rpc.create(**COORDS, title='Group: room')['session_id']
    real = time.time
    offset = [0.0]
    monkeypatch.setattr(time, 'time', lambda: real() + offset[0])

    def settle(task_id, generation, text):
        args = dict(**COORDS, session_id=sid, prompt=task_id, task=HostedTaskIdentity('room', task_id, 'thread', 'turn'),
                    execution_generation=generation)
        receipt = rpc.submit(**args, on_terminal=lambda value: None)
        row = authority.persistence.admissions.claim(epoch=authority.epoch, session_id=sid)
        authority.persistence.admissions.settle(epoch=authority.epoch, admission_id=row.admission_id, generation=row.generation,
                                                outcome='completed', result={'result': {'final_response': text}, 'usage': {}})
        return args, receipt['admission_id']

    def expire():
        offset[0] = RETRY_HORIZON_S + 3600.0
        return authority.persistence.admissions.prune_settled_results()

    return authority, rpc, sid, settle, expire


def test_a_retry_of_a_pruned_task_is_refused_as_expired_and_never_runs_again(room):
    authority, rpc, sid, settle, expire = room
    args, admission_id = settle('task', 1, 'reply')
    assert expire().pruned == 1
    with pytest.raises(AuthorityRefusal) as refused:
        rpc.submit(**args, on_terminal=lambda receipt: None)
    assert refused.value.reason == 'result_expired'
    assert [row.admission_id for row in authority.persistence.admissions.list(session_id=sid, pending_only=False)] == [admission_id]
    assert rpc.callbacks == {}


def test_a_pruned_result_does_not_break_the_room_reads_that_list_every_terminal_row(room):
    _, rpc, sid, settle, expire = room
    settle('old', 1, 'old reply')
    assert expire().pruned == 1
    _, fresh_id = settle('fresh', 2, 'fresh reply')
    history = rpc.history(**COORDS, session_id=sid)
    assert [entry['content'] for entry in history[-1:]] == ['fresh reply']
    assert 'old reply' not in [entry.get('content') for entry in history]
    assert [receipt['message_id'] for receipt in rpc.results(**COORDS, session_id=sid)] == [fresh_id]
    assert rpc.info(**COORDS, session_id=sid)['status'] == 'idle'


def test_asking_for_a_pruned_receipt_by_id_is_refused_as_expired(room):
    _, rpc, sid, settle, expire = room
    _, admission_id = settle('old', 1, 'old reply')
    expire()
    with pytest.raises(AuthorityRefusal) as refused:
        rpc.results(**COORDS, session_id=sid, admission_ids=[admission_id])
    assert refused.value.reason == 'result_expired'
