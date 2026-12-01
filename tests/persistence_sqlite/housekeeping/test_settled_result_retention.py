from __future__ import annotations

import json
import math
import sqlite3

import pytest

from persistence.authority.admissions import SETTLED_RESULT_PRUNE_BATCH
from persistence.authority.vocabulary import RETRY_HORIZON_S
from persistence.core.errors import AuthorityRefusal
from persistence.sqlite.conversation._store.terminal import RESULT_PREFIX
from session_retention import SETTLED_RESULT_PRUNE_KEY, run_settled_admission_retention, settled_result_retention_pass
from tests.fixtures.storage_seed import seed_session

BACKLOG = 4_000
SESSION = "backlog"
T0 = 1_800_000_000.0
DAY = 86_400.0


class Injected(Exception):
    pass


def _seed_backlog(store):
    seed_session(store, SESSION, "api_server")
    for index in range(50):
        store.state_meta.set(f"gateway.local_policy.v1:policy-{index}", json.dumps({"session_id": f"policy-{index}"}))
    blob = json.dumps({"result": {"final_response": "x" * 2_000}, "usage": {}})

    def seed(conn):
        conn.executemany(
            "INSERT INTO session_admissions(admission_id,request_id,principal_id,target_session_id,lineage_json,payload_json,"
            "payload_digest,intent,status,outcome,owner_epoch,generation) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            [(f"adm-{i}", f"req-{i}", "api", SESSION, f'["{SESSION}"]', "{}", f"digest-{i}", "queue", "terminal", "completed", 1, i + 1)
             for i in range(BACKLOG)])
        conn.executemany("INSERT INTO state_meta(key,value) VALUES(?,?)", [(f"{RESULT_PREFIX}adm-{i}", blob) for i in range(BACKLOG)])
    store.holder()._execute_write(seed)
    return store


@pytest.fixture
def backlog(backend, scope_a):
    return _seed_backlog(backend.open(scope_a))


def _results(store) -> int:
    with store.holder()._read_ctx() as conn:
        return conn.execute("SELECT COUNT(*) FROM state_meta WHERE key GLOB ?", (RESULT_PREFIX + "*",)).fetchone()[0]


def _policies(store) -> int:
    with store.holder()._read_ctx() as conn:
        return conn.execute("SELECT COUNT(*) FROM state_meta WHERE key GLOB 'gateway.local_policy.v1:*'").fetchone()[0]


def _unstamped(store) -> int:
    with store.holder()._read_ctx() as conn:
        return conn.execute("SELECT COUNT(*) FROM session_admissions WHERE settled_at IS NULL").fetchone()[0]


def _recording(store):
    steps = []

    def prune(**kwargs):
        step = store.admissions.prune_settled_results(**kwargs)
        steps.append(step)
        return step
    return prune, steps


UNBOUNDED_BUDGET_S = 30.0


def _pass(store, now, *, sleeps=None, **options):
    sleeps = [] if sleeps is None else sleeps
    options.setdefault("budget_s", UNBOUNDED_BUDGET_S)
    return run_settled_admission_retention(store, clock=lambda: now, sleep=sleeps.append, **options), sleeps


def test_the_backlog_is_stamped_on_the_first_pass_and_removed_a_horizon_later_in_bounded_batches(backlog):
    store = backlog
    first, sleeps = _pass(store, T0)
    batches = math.ceil(BACKLOG / SETTLED_RESULT_PRUNE_BATCH) + 1
    assert (first["stamped"], first["pruned"], first["batches"], first["complete"]) == (BACKLOG, 0, batches, True)
    assert len(sleeps) == batches - 1
    assert (_results(store), _unstamped(store), _policies(store)) == (BACKLOG, 0, 50)
    assert store.state_meta.get(SETTLED_RESULT_PRUNE_KEY) == str(T0)

    still_inside, _ = _pass(store, T0 + DAY / 2)
    assert still_inside["skipped"] is True and _results(store) == BACKLOG

    second, _ = _pass(store, T0 + RETRY_HORIZON_S + 2 * DAY)
    assert (second["stamped"], second["pruned"], second["complete"]) == (0, BACKLOG, True)
    assert (_results(store), _policies(store)) == (0, 50)
    assert store.admissions.get(admission_id="adm-7").status == "terminal"
    assert store.admissions.result_expired(admission_id="adm-7", now=T0 + RETRY_HORIZON_S + 2 * DAY) is True
    again, _ = _pass(store, T0 + RETRY_HORIZON_S + 4 * DAY)
    assert (again["stamped"], again["pruned"]) == (0, 0)


def test_no_write_transaction_touches_more_than_a_batch(backlog):
    store = backlog
    run_settled_admission_retention(store, clock=lambda: T0, sleep=lambda _s: None, budget_s=UNBOUNDED_BUDGET_S)
    prune, steps = _recording(store)
    after = T0 + RETRY_HORIZON_S + 2 * DAY
    settled_result_retention_pass(prune, get_meta=store.state_meta.get, set_meta=store.state_meta.set, clock=lambda: after, sleep=lambda _s: None,
                                  budget_s=UNBOUNDED_BUDGET_S)
    assert steps and max(max(step.stamped, step.pruned) for step in steps) <= SETTLED_RESULT_PRUNE_BATCH
    assert sum(step.pruned for step in steps) == BACKLOG and _results(store) == 0


def test_a_failure_inside_a_batch_rolls_that_batch_back_whole_and_the_next_pass_finishes(backlog):
    store = backlog
    run_settled_admission_retention(store, clock=lambda: T0, sleep=lambda _s: None, budget_s=UNBOUNDED_BUDGET_S)
    after = T0 + RETRY_HORIZON_S + 2 * DAY
    holder = store.holder()
    real = holder._execute_write
    calls = {"n": 0}

    def failing_third(fn, *args, **kwargs):
        calls["n"] += 1
        if calls["n"] != 3:
            return real(fn, *args, **kwargs)

        def run(conn):
            fn(conn)
            raise Injected
        return real(run, *args, **kwargs)

    holder._execute_write = failing_third
    try:
        interrupted, _ = _pass(store, after)
    finally:
        del holder._execute_write
    assert interrupted["complete"] is False and "error" in interrupted
    assert _results(store) == BACKLOG - 2 * SETTLED_RESULT_PRUNE_BATCH
    assert store.state_meta.get(SETTLED_RESULT_PRUNE_KEY) == str(T0)
    with holder._read_ctx() as conn:
        assert conn.execute("SELECT COUNT(*) FROM session_admissions").fetchone()[0] == BACKLOG
    finished, _ = _pass(store, after + 1)
    assert (finished["pruned"], finished["complete"]) == (BACKLOG - 2 * SETTLED_RESULT_PRUNE_BATCH, True)
    assert _results(store) == 0


def test_a_pass_that_hits_its_batch_budget_is_not_recorded_so_the_next_tick_continues(backlog):
    store = backlog
    first, _ = _pass(store, T0, max_batches=3)
    assert (first["batches"], first["complete"], first["stamped"]) == (3, False, 3 * SETTLED_RESULT_PRUNE_BATCH)
    assert store.state_meta.get(SETTLED_RESULT_PRUNE_KEY) is None
    rest, _ = _pass(store, T0 + 60)
    assert (rest["complete"], rest["stamped"]) == (True, BACKLOG - 3 * SETTLED_RESULT_PRUNE_BATCH)
    assert _unstamped(store) == 0 and store.state_meta.get(SETTLED_RESULT_PRUNE_KEY) == str(T0 + 60)


def test_the_gateway_state_db_maintenance_chore_stamps_without_any_retention_setting():
    from gateway.run import _housekeeping_state_db_maintenance
    from persistence_assembly import open_persistence, profile_scope, store_location

    scope = profile_scope()
    store = open_persistence(scope, eager=True)
    seed_session(store, SESSION, "api_server")
    epoch = store.runtime.begin_epoch(instance_id="chore")
    store.admissions.admit(epoch=epoch, principal_id="api", session_id=SESSION, request_id="r1", payload={"text": "r1"})
    claimed = store.admissions.claim(epoch=epoch, session_id=SESSION)
    store.admissions.settle(epoch=epoch, admission_id=claimed.admission_id, generation=claimed.generation, outcome="completed",
                            result={"result": {"final_response": "x"}})
    store.close()
    with sqlite3.connect(store_location(scope)) as conn:
        conn.execute("UPDATE session_admissions SET settled_at=NULL")
    _housekeeping_state_db_maintenance()
    with sqlite3.connect(store_location(scope)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM session_admissions WHERE settled_at IS NULL").fetchone()[0] == 0
        assert conn.execute("SELECT value FROM state_meta WHERE key=?", (SETTLED_RESULT_PRUNE_KEY,)).fetchone() is not None


def test_a_batch_stops_at_its_time_budget_and_a_later_pass_still_converges(backlog):
    store = backlog
    run_settled_admission_retention(store, clock=lambda: T0, sleep=lambda _s: None, budget_s=UNBOUNDED_BUDGET_S)
    after = T0 + RETRY_HORIZON_S + 2 * DAY
    prune, steps = _recording(store)
    cut = settled_result_retention_pass(prune, get_meta=store.state_meta.get, set_meta=store.state_meta.set, clock=lambda: after,
                                        sleep=lambda _s: None, budget_s=0.0, max_batches=5)
    assert [(step.pruned, step.more) for step in steps] == [(1, True)] * 5
    assert (cut["complete"], _results(store)) == (False, BACKLOG - 5)
    finished, _ = _pass(store, after + 1)
    assert (finished["pruned"], finished["complete"], _results(store)) == (BACKLOG - 5, True, 0)


@pytest.mark.parametrize("budget", [-1.0, 60.0, True, None, "0.05"])
def test_a_budget_outside_zero_to_a_minute_is_invalid(backlog, budget):
    with pytest.raises(AuthorityRefusal):
        backlog.admissions.prune_settled_results(budget_s=budget)
