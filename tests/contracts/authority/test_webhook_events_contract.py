"""Contract cases for the webhook event verbs of ``CoordinationRepository``: who gets an event, what an attempt costs, when an event is given up, and what the prune may delete. The clock is pinned through ``time.time``."""

from __future__ import annotations

import pytest

from persistence.authority import webhook_events
from persistence.authority.owner_stamp import OwnerStamp, RecordedOwner
from tests.contracts._concurrency import run_concurrently

NOW = 1_800_000_000.0
ME = OwnerStamp(pid=22, started_at=222)
OTHER = OwnerStamp(pid=11, started_at=111)
HOUR = 3600.0


@pytest.fixture
def clock(monkeypatch):
    now = [NOW]
    monkeypatch.setattr("time.time", lambda: now[0])
    return now


@pytest.fixture
def ledger(backend, scope_a, clock):
    return backend.open(scope_a).coordination


def add(ledger, delivery: str, *, job: str = "job", route: str = "pr", text: str = "", quiet: bool = False) -> bool:
    return ledger.record_webhook_event(route=route, delivery_id=delivery, job_ref=job, event_type="push", text=text or delivery, quiet=quiet)


def claim(ledger, claim_id: str = "run", *, jobs=("job",), owner: OwnerStamp = ME) -> list[str]:
    return [event.text for event in ledger.claim_webhook_events(job_refs=jobs, claim_id=claim_id, owner=owner)]


def fail(ledger, claim_id: str = "run", error: str = "429"):
    return ledger.release_webhook_events(claim_id=claim_id, error=error, spend_attempt=True)


def test_a_delivery_id_is_accepted_once_per_route_in_every_state(ledger):
    assert add(ledger, "d1") is True
    assert add(ledger, "d1") is False
    assert add(ledger, "d1", route="issues") is True
    claim(ledger)
    assert add(ledger, "d1") is False
    assert ledger.settle_webhook_events(claim_id="run") == 2
    assert add(ledger, "d1") is False
    assert claim(ledger) == []


def test_a_claim_takes_every_waiting_event_of_its_job_in_arrival_order_whatever_the_clock_says(ledger, clock):
    add(ledger, "first", route="pr")
    clock[0] -= 500  # the clock was set back between the two
    add(ledger, "second", route="issues")
    add(ledger, "by-name", job="name")
    add(ledger, "foreign", job="other")
    assert claim(ledger, jobs=("job", "name")) == ["first", "second", "by-name"]
    assert ledger.list_pending_webhook_jobs() == ("other",)


def test_two_processes_never_claim_the_same_event(ledger):
    for number in range(40):
        add(ledger, f"d{number}")
    one, two = run_concurrently(lambda: claim(ledger, "a", owner=ME), lambda: claim(ledger, "b", owner=OTHER))
    assert sorted(one + two) == sorted(f"d{number}" for number in range(40))
    assert ledger.settle_webhook_events(claim_id="a") == len(one)


def test_failed_runs_wait_longer_each_time_until_the_events_are_given_up(ledger, clock):
    add(ledger, "d1", route="pr")
    add(ledger, "d2", route="issues")
    waits, abandoned = [], ()
    while not abandoned:
        assert claim(ledger) == ["d1", "d2"]
        released = fail(ledger, error="x" * 600)
        abandoned = released.abandoned
        if released.next_attempt_at is not None:
            waits.append(released.next_attempt_at - clock[0])
            clock[0] = released.next_attempt_at
    assert waits[:5] == [60, 300, 900, 3600, 3600]
    assert len(waits) == webhook_events.WEBHOOK_EVENT_MAX_ATTEMPTS - 1
    assert sorted((lost.route, lost.job_ref, lost.count, len(lost.last_error)) for lost in abandoned) == [("issues", "job", 1, 500), ("pr", "job", 1, 500)]
    assert claim(ledger) == [] and add(ledger, "d1") is False


def test_runs_that_new_events_start_during_a_backoff_do_not_burn_the_waiting_events_attempts(ledger, clock):
    add(ledger, "waiting")
    claim(ledger)
    fail(ledger)
    for number in range(3 * webhook_events.WEBHOOK_EVENT_MAX_ATTEMPTS):
        clock[0] += 10
        add(ledger, f"new-{number}")
        assert claim(ledger)[0] == "waiting"
        assert fail(ledger).abandoned == ()


def test_a_refused_fire_costs_nothing_but_the_age_bound_still_ends_it(ledger, clock):
    add(ledger, "d1")
    clock[0] += 72 * HOUR  # a gateway downtime does not count: no run was offered the event yet
    for _ in range(3 * webhook_events.WEBHOOK_EVENT_MAX_ATTEMPTS):
        claim(ledger)
        released = ledger.release_webhook_events(claim_id="run", error="paused", spend_attempt=False)
        assert (released.next_attempt_at, released.abandoned) == (0.0, ())
    clock[0] += 24 * HOUR + 1
    claim(ledger)
    released = ledger.release_webhook_events(claim_id="run", error="paused", spend_attempt=False)
    assert released.next_attempt_at is None and [lost.last_error for lost in released.abandoned] == ["paused"]


def test_a_clock_set_far_back_does_not_freeze_the_attempts(ledger, clock):
    add(ledger, "d1")
    claim(ledger)
    fail(ledger)
    clock[0] -= 30 * 24 * HOUR
    for _ in range(webhook_events.WEBHOOK_EVENT_MAX_ATTEMPTS - 1):
        claim(ledger)
        released = fail(ledger)
        clock[0] = released.next_attempt_at or clock[0]
    assert [lost.count for lost in released.abandoned] == [1]


def test_only_dead_owners_lose_their_claims_and_a_crash_costs_an_attempt(ledger):
    add(ledger, "dead", job="a")
    add(ledger, "alive", job="b")
    claim(ledger, "c1", jobs=("a",), owner=OTHER)
    claim(ledger, "c2", jobs=("b",), owner=ME)
    assert ledger.list_webhook_claim_owners() == {RecordedOwner(11, 111), RecordedOwner(22, 222)}
    dead = frozenset({RecordedOwner(11, 111)})
    assert ledger.recover_webhook_events(dead_owners=dead) == ()
    assert ledger.list_pending_webhook_jobs(due_only=True) == ("a",)
    # The run of the claim that was taken away reports late: it settles nothing.
    assert ledger.settle_webhook_events(claim_id="c1") == 0
    for _ in range(webhook_events.WEBHOOK_EVENT_MAX_ATTEMPTS - 2):
        claim(ledger, "c1", jobs=("a",), owner=OTHER)
        assert ledger.recover_webhook_events(dead_owners=dead) == ()
    claim(ledger, "c1", jobs=("a",), owner=OTHER)
    assert [lost.job_ref for lost in ledger.recover_webhook_events(dead_owners=dead)] == ["a"]


def test_due_only_leaves_out_a_job_in_its_backoff(ledger, clock):
    add(ledger, "d1")
    claim(ledger)
    due_at = fail(ledger).next_attempt_at
    assert ledger.list_pending_webhook_jobs() == ("job",)
    assert ledger.list_pending_webhook_jobs(due_only=True) == ()
    clock[0] = due_at
    assert ledger.list_pending_webhook_jobs(due_only=True) == ("job",)


def test_finished_events_are_pruned_by_age_and_waiting_ones_never(ledger, clock):
    add(ledger, "done")
    claim(ledger)
    ledger.settle_webhook_events(claim_id="run")
    add(ledger, "waiting", job="paused-job")
    clock[0] += 13 * 24 * HOUR
    add(ledger, "next")
    claim(ledger)
    ledger.settle_webhook_events(claim_id="run")
    assert add(ledger, "done") is False
    clock[0] += 2 * 24 * HOUR
    add(ledger, "later")
    claim(ledger)
    ledger.settle_webhook_events(claim_id="run")
    assert add(ledger, "done") is True
    assert add(ledger, "next") is False
    assert claim(ledger, jobs=("paused-job",)) == ["waiting"]


def test_the_text_is_cut_to_its_cap(ledger):
    add(ledger, "d1", text="x" * 5000)
    assert [len(text) for text in claim(ledger)] == [webhook_events.WEBHOOK_EVENT_TEXT_MAX_CHARS]


def test_a_quiet_event_makes_no_job_pending_and_goes_only_with_a_waking_one(ledger):
    assert add(ledger, "q1", quiet=True) is True
    assert add(ledger, "q1") is False
    add(ledger, "q2", job="name", quiet=True)
    assert ledger.list_pending_webhook_jobs() == ledger.list_pending_webhook_jobs(due_only=True) == ()
    assert ledger.list_pending_webhook_jobs(include_quiet=True) == ("job", "name")
    assert claim(ledger, jobs=("job", "name")) == []
    add(ledger, "d1")
    claimed = ledger.claim_webhook_events(job_refs=("job", "name"), claim_id="run", owner=ME)
    assert [(event.text, event.quiet) for event in claimed] == [("", True), ("", True), ("d1", False)]
    assert ledger.settle_webhook_events(claim_id="run") == 3
    assert ledger.list_pending_webhook_jobs(include_quiet=True) == ()


def test_the_retry_time_and_the_loss_report_come_from_waking_events_only(ledger, clock):
    add(ledger, "old", job="a")
    for _ in range(2):
        claim(ledger, jobs=("a",))
        clock[0] = fail(ledger).next_attempt_at
    add(ledger, "q1", job="a", quiet=True)
    for _ in range(webhook_events.WEBHOOK_EVENT_MAX_ATTEMPTS - 2):
        claim(ledger, jobs=("a",))
        released = fail(ledger)
        clock[0] = released.next_attempt_at or clock[0] + HOUR
    assert (released.next_attempt_at, [lost.count for lost in released.abandoned]) == (None, [1])
    assert ledger.list_pending_webhook_jobs(include_quiet=True) == ("a",)
    add(ledger, "new", job="a")
    claim(ledger, jobs=("a",))
    assert fail(ledger).next_attempt_at - clock[0] == 60


def test_waiting_quiet_events_are_pruned_by_age_and_waiting_waking_ones_are_not(ledger, clock):
    add(ledger, "waking")
    add(ledger, "old", quiet=True)
    clock[0] += 13 * 24 * HOUR
    add(ledger, "recent", quiet=True)
    clock[0] += 2 * 24 * HOUR
    add(ledger, "new", quiet=True)
    assert [add(ledger, delivery, quiet=True) for delivery in ("waking", "recent", "old")] == [False, False, True]


def test_waiting_quiet_events_share_the_row_cap_of_finished_ones(backend, scope_a, clock, monkeypatch):
    for module in ("persistence.sqlite.gateway._webhook_events", "tests.contracts._reference.authority.coordination_webhook_events"):
        monkeypatch.setattr(f"{module}.WEBHOOK_EVENT_MAX_FINISHED_ROWS", 3)
    ledger = backend.open(scope_a).coordination
    add(ledger, "waking", job="paused")
    add(ledger, "done")
    claim(ledger)
    ledger.settle_webhook_events(claim_id="run")
    for number in range(3):
        add(ledger, f"q{number}", quiet=True)
    assert [add(ledger, delivery) for delivery in ("waking", "q0", "q2", "done")] == [False, False, False, True]


def test_a_quiet_event_that_runs_out_ends_without_a_loss_report(ledger, clock):
    add(ledger, "q1", quiet=True)
    for number in range(webhook_events.WEBHOOK_EVENT_MAX_ATTEMPTS):
        clock[0] += HOUR
        add(ledger, f"d{number}")
        claim(ledger, "one")
        released = fail(ledger, "one")
    assert [lost.count for lost in released.abandoned] == [1]  # d0; q1 is not counted
    assert ledger.list_pending_webhook_jobs(include_quiet=True) == ("job",)
    ledger.claim_webhook_events(job_refs=("job",), claim_id="last", owner=ME)
    assert ledger.settle_webhook_events(claim_id="last") == webhook_events.WEBHOOK_EVENT_MAX_ATTEMPTS - 1
