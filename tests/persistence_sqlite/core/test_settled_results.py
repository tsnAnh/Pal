import time

import pytest

import hermes_state_runtime as rt
from hermes_state import SessionDB
from persistence.authority.vocabulary import RETRY_HORIZON_S

FAR = RETRY_HORIZON_S + 3600.0
ANSWER = {'result': {'final_response': 'done'}, 'usage': {}}


@pytest.fixture
def db(tmp_path):
    handle = SessionDB(db_path=tmp_path / 'state.db')
    handle.create_session('s', source='test')
    yield handle
    handle.close()


def _settled(db, request_id):
    epoch = rt.begin_runtime_epoch(db, instance_id='boot')
    row = rt.admit_session_input(db, epoch=epoch, principal_id='human', session_id='s', request_id=request_id, payload={'text': request_id})
    claimed = rt.claim_session_input(db, epoch=epoch, session_id='s')
    rt.settle_session_input(db, epoch=epoch, admission_id=claimed['admission_id'], generation=claimed['generation'],
                            outcome='completed', result=ANSWER)
    return row['admission_id']


def _row(db, admission_id):
    return db._conn.execute('SELECT settled_at FROM session_admissions WHERE admission_id=?', (admission_id,)).fetchone()


def _stored(db, admission_id):
    return db.get_meta('gateway.admission.result.v1.' + admission_id)


def test_the_legacy_runtime_stamps_the_terminal_row_and_the_prune_removes_only_the_expired_result(db):
    admission_id = _settled(db, 'one')
    assert _row(db, admission_id)['settled_at'] is not None
    assert db.get_meta('gateway.admission.result.v1.' + admission_id) is not None
    inside = db.prune_settled_results(now=time.time() + RETRY_HORIZON_S - 3600.0)
    assert (inside.stamped, inside.pruned) == (0, 0)
    assert _stored(db, admission_id) is not None
    expired = db.prune_settled_results(now=time.time() + FAR)
    assert (expired.stamped, expired.pruned, expired.more) == (0, 1, False)
    assert _stored(db, admission_id) is None
    assert rt.get_session_admission(db, admission_id=admission_id)['status'] == 'terminal'


def test_rows_without_a_stamp_are_stamped_then_aged_by_the_gated_legacy_pass(db):
    admission_id = _settled(db, 'one')
    db._execute_write(lambda conn: conn.execute('UPDATE session_admissions SET settled_at=NULL'))
    first = db.maybe_prune_settled_admissions(clock=lambda: 1_800_000_000.0, sleep=lambda _s: None)
    assert (first['stamped'], first['pruned'], first['complete']) == (1, 0, True)
    assert _stored(db, admission_id) is not None
    assert db.maybe_prune_settled_admissions(clock=lambda: 1_800_000_000.0 + 3600.0, sleep=lambda _s: None)['skipped'] is True
    later = db.maybe_prune_settled_admissions(clock=lambda: 1_800_000_000.0 + FAR + 86_400.0, sleep=lambda _s: None)
    assert (later['stamped'], later['pruned']) == (0, 1)
    assert _stored(db, admission_id) is None
