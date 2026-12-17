import time

import pytest

from persistence.authority.vocabulary import RETRY_HORIZON_S
from persistence.sqlite.authority._admission_store import (
    admit_session_input, claim_session_input, get_session_admission, settle_session_input,
)
from persistence.sqlite.authority._runtime_ends import begin_runtime_epoch
from persistence.sqlite.conversation._store.sessions import create_session
from persistence.sqlite.conversation._store.terminal import RESULT_PREFIX
from session_retention import run_settled_admission_retention

FAR = RETRY_HORIZON_S + 3600.0
ANSWER = {'result': {'final_response': 'done'}, 'usage': {}}


@pytest.fixture
def db(backend, scope_a):
    store = backend.open(scope_a)
    create_session(store.holder(), 's', source='test')
    return store


def _settled(db, request_id):
    holder = db.holder()
    epoch = begin_runtime_epoch(holder, instance_id='boot')
    row, _ = admit_session_input(holder, epoch=epoch, principal_id='human', session_id='s', request_id=request_id, payload={'text': request_id})
    claimed = claim_session_input(holder, epoch=epoch, session_id='s')
    settle_session_input(holder, epoch=epoch, admission_id=claimed['admission_id'], generation=claimed['generation'],
                         outcome='completed', result=ANSWER)
    return row['admission_id']


def _row(db, admission_id):
    with db.holder()._read_ctx() as conn:
        return conn.execute('SELECT settled_at FROM session_admissions WHERE admission_id=?', (admission_id,)).fetchone()


def _stored(db, admission_id):
    return db.state_meta.get(RESULT_PREFIX + admission_id)


def test_the_legacy_runtime_stamps_the_terminal_row_and_the_prune_removes_only_the_expired_result(db):
    admission_id = _settled(db, 'one')
    assert _row(db, admission_id)['settled_at'] is not None
    assert db.state_meta.get(RESULT_PREFIX + admission_id) is not None
    inside = db.admissions.prune_settled_results(now=time.time() + RETRY_HORIZON_S - 3600.0)
    assert (inside.stamped, inside.pruned) == (0, 0)
    assert _stored(db, admission_id) is not None
    expired = db.admissions.prune_settled_results(now=time.time() + FAR)
    assert (expired.stamped, expired.pruned, expired.more) == (0, 1, False)
    assert _stored(db, admission_id) is None
    assert get_session_admission(db.holder(), admission_id=admission_id)['status'] == 'terminal'


def test_rows_without_a_stamp_are_stamped_then_aged_by_the_gated_legacy_pass(db):
    admission_id = _settled(db, 'one')
    db.holder()._execute_write(lambda conn: conn.execute('UPDATE session_admissions SET settled_at=NULL'))
    first = run_settled_admission_retention(db, clock=lambda: 1_800_000_000.0, sleep=lambda _s: None)
    assert (first['stamped'], first['pruned'], first['complete']) == (1, 0, True)
    assert _stored(db, admission_id) is not None
    assert run_settled_admission_retention(db, clock=lambda: 1_800_000_000.0 + 3600.0, sleep=lambda _s: None)['skipped'] is True
    later = run_settled_admission_retention(db, clock=lambda: 1_800_000_000.0 + FAR + 86_400.0, sleep=lambda _s: None)
    assert (later['stamped'], later['pruned']) == (0, 1)
    assert _stored(db, admission_id) is None
