from __future__ import annotations

import time

import pytest

from persistence import AuthorityRefusal
from persistence.authority.admissions import SETTLED_RESULT_PRUNE_BATCH
from persistence.authority.vocabulary import RETRY_HORIZON_S
from persistence.conversation.sessions import NewSession
from tests.contracts._scopes import MEDIA_ROOT

SESSION = "sess-retention"
PRINCIPAL = "principal-retention"
PAST_THE_HORIZON = RETRY_HORIZON_S + 3600.0


def _seed(store) -> int:
    store.sessions.create(NewSession(session_id=SESSION, source="contract"))
    return store.runtime.begin_epoch(instance_id="instance-retention")


def _settle(store, epoch: int, request_id: str, answer: str = "done"):
    record, created = store.admissions.admit(epoch=epoch, principal_id=PRINCIPAL, session_id=SESSION, request_id=request_id, payload={"text": request_id})
    assert created
    claimed = store.admissions.claim(epoch=epoch, session_id=SESSION)
    store.admissions.settle(epoch=epoch, admission_id=record.admission_id, generation=claimed.generation, outcome="completed",
                            result={"result": {"final_response": answer}})
    return record


def _later(seconds: float) -> float:
    return time.time() + seconds


def test_a_retry_inside_the_horizon_is_deduplicated_and_keeps_its_result(backend, scope_a):
    store = backend.open(scope_a)
    epoch = _seed(store)
    record = _settle(store, epoch, "r1")
    outcome = store.admissions.prune_settled_results(now=_later(RETRY_HORIZON_S - 3600.0))
    assert (outcome.stamped, outcome.pruned) == (0, 0)
    assert store.admissions.settled_result(admission_id=record.admission_id).result == {"result": {"final_response": "done"}}
    assert store.admissions.result_expired(admission_id=record.admission_id, now=_later(RETRY_HORIZON_S - 3600.0)) is False
    retried, created = store.admissions.admit(epoch=epoch, principal_id=PRINCIPAL, session_id=SESSION, request_id="r1", payload={"text": "r1"})
    assert (retried.admission_id, created) == (record.admission_id, False)


def test_a_retry_after_the_horizon_finds_its_row_without_a_result_and_is_never_admitted_again(backend, scope_a):
    store = backend.open(scope_a)
    epoch = _seed(store)
    record = _settle(store, epoch, "r1")
    outcome = store.admissions.prune_settled_results(now=_later(PAST_THE_HORIZON))
    assert (outcome.stamped, outcome.pruned, outcome.more) == (0, 1, False)
    assert store.admissions.settled_result(admission_id=record.admission_id) is None
    assert store.admissions.result_expired(admission_id=record.admission_id, now=_later(PAST_THE_HORIZON)) is True
    retried, created = store.admissions.admit(epoch=epoch, principal_id=PRINCIPAL, session_id=SESSION, request_id="r1", payload={"text": "r1"})
    assert (retried.admission_id, retried.status, created) == (record.admission_id, "terminal", False)
    assert [row.admission_id for row in store.admissions.list(session_id=SESSION, pending_only=False)] == [record.admission_id]
    again = store.admissions.prune_settled_results(now=_later(PAST_THE_HORIZON))
    assert (again.stamped, again.pruned) == (0, 0)


def test_a_result_is_expired_only_once_the_clock_passes_its_horizon(backend, scope_a):
    store = backend.open(scope_a)
    epoch = _seed(store)
    record = _settle(store, epoch, "r1")
    store.admissions.prune_settled_results(now=_later(PAST_THE_HORIZON))
    assert store.admissions.result_expired(admission_id=record.admission_id, now=time.time()) is False
    assert store.admissions.result_expired(admission_id="adm-absent", now=_later(PAST_THE_HORIZON)) is False


def test_a_row_that_is_not_terminal_is_never_pruned_or_expired(backend, scope_a):
    store = backend.open(scope_a)
    epoch = _seed(store)
    queued, _ = store.admissions.admit(epoch=epoch, principal_id=PRINCIPAL, session_id=SESSION, request_id="queued", payload={"text": "queued"})
    far = _later(10 * PAST_THE_HORIZON)
    outcome = store.admissions.prune_settled_results(now=far)
    assert (outcome.stamped, outcome.pruned) == (0, 0)
    assert store.admissions.result_expired(admission_id=queued.admission_id, now=far) is False
    claimed = store.admissions.claim(epoch=epoch, session_id=SESSION)
    assert claimed.admission_id == queued.admission_id and claimed.status == "started"
    assert store.admissions.prune_settled_results(now=far).pruned == 0
    assert store.admissions.result_expired(admission_id=queued.admission_id, now=far) is False
    assert store.admissions.mark_unknown(epoch=epoch, admission_id=queued.admission_id, generation=claimed.generation) == "unknown"
    assert store.admissions.prune_settled_results(now=far).pruned == 0
    assert store.admissions.result_expired(admission_id=queued.admission_id, now=far) is False
    assert store.admissions.list(session_id=SESSION)[0].status == "unknown"


def test_a_steering_transfer_is_never_pruned_or_expired(backend, scope_a):
    store = backend.open(scope_a)
    epoch = _seed(store)
    store.admissions.admit(epoch=epoch, principal_id=PRINCIPAL, session_id=SESSION, request_id="running", payload={"text": "running"})
    claimed = store.admissions.claim(epoch=epoch, session_id=SESSION)
    steered, _ = store.admissions.admit(epoch=epoch, principal_id=PRINCIPAL, session_id=SESSION, request_id="steered", payload={"text": "steered"})
    transfer, created = store.admissions.steer(epoch=epoch, admission_id=steered.admission_id, generation=claimed.generation)
    assert created and (transfer.status, transfer.outcome) == ("terminal", "steering")
    far = _later(10 * PAST_THE_HORIZON)
    assert store.admissions.prune_settled_results(now=far).pruned == 0
    assert store.admissions.result_expired(admission_id=steered.admission_id, now=far) is False


def test_rows_an_older_release_settled_are_stamped_and_kept_on_the_first_pass(backend, scope_a):
    store = backend.open(scope_a)
    epoch = _seed(store)
    record = _settle(store, epoch, "r1")
    store.admissions.seed_unstamped(record.admission_id)
    far = _later(10 * PAST_THE_HORIZON)
    assert store.admissions.result_expired(admission_id=record.admission_id, now=far) is False
    first = store.admissions.prune_settled_results(now=far)
    assert (first.stamped, first.pruned) == (1, 0)
    assert store.admissions.settled_result(admission_id=record.admission_id).result == {"result": {"final_response": "done"}}
    assert store.admissions.result_expired(admission_id=record.admission_id, now=far) is False
    second = store.admissions.prune_settled_results(now=far + PAST_THE_HORIZON)
    assert (second.stamped, second.pruned) == (0, 1)
    assert store.admissions.result_expired(admission_id=record.admission_id, now=far + PAST_THE_HORIZON) is True


def test_a_backlog_converges_in_bounded_batches(backend, scope_a):
    store = backend.open(scope_a)
    epoch = _seed(store)
    records = [_settle(store, epoch, f"r{i}", answer=f"answer {i}") for i in range(5)]
    for record in records:
        store.admissions.seed_unstamped(record.admission_id)
    far = _later(10 * PAST_THE_HORIZON)
    stamping = [store.admissions.prune_settled_results(batch=2, now=far) for _ in range(3)]
    assert [(step.stamped, step.pruned, step.more) for step in stamping] == [(2, 0, True), (2, 0, True), (1, 0, False)]
    pruning = [store.admissions.prune_settled_results(batch=2, now=far + PAST_THE_HORIZON) for _ in range(3)]
    assert [(step.stamped, step.pruned, step.more) for step in pruning] == [(0, 2, True), (0, 2, True), (0, 1, False)]
    assert [store.admissions.settled_result(admission_id=record.admission_id) for record in records] == [None] * 5
    assert all(store.admissions.result_expired(admission_id=record.admission_id, now=far + PAST_THE_HORIZON) for record in records)


def test_a_prune_touches_no_other_durable_key(backend, scope_a):
    store = backend.open(scope_a)
    epoch = _seed(store)
    _settle(store, epoch, "r1")
    keys = {"gateway.local_policy.v1:sess-retention": '{"session_id":"sess-retention"}', "gateway.retired_session.v1.gone": '{"retired_at":1}', "unrelated": "kept"}
    for key, value in keys.items():
        store.state_meta.set(key, value)
    assert store.admissions.prune_settled_results(now=_later(PAST_THE_HORIZON)).pruned == 1
    assert {key: store.state_meta.get(key) for key in keys} == keys


@pytest.mark.parametrize("batch", [0, -1, True, 1.5, "3"])
def test_a_batch_below_one_or_not_an_integer_is_invalid_params(backend, scope_a, batch):
    store = backend.open(scope_a)
    _seed(store)
    with pytest.raises(AuthorityRefusal, match="^invalid_params$"):
        store.admissions.prune_settled_results(batch=batch)


def test_the_default_batch_is_a_few_hundred_rows():
    assert 100 <= SETTLED_RESULT_PRUNE_BATCH <= 500


def test_a_result_pruned_before_its_session_was_deleted_still_reads_as_expired(backend, scope_a):
    store = backend.open(scope_a)
    epoch = _seed(store)
    record = _settle(store, epoch, "r1")
    assert store.admissions.prune_settled_results(now=_later(PAST_THE_HORIZON)).pruned == 1
    store.sessions.delete(SESSION, media_root=MEDIA_ROOT)
    assert store.admissions.settled_result(admission_id=record.admission_id) is None
    assert store.admissions.result_expired(admission_id=record.admission_id, now=_later(PAST_THE_HORIZON)) is True
