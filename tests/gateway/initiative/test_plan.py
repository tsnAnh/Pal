"""When a batch of pending signals may become a turn, decided from the policy verdicts alone."""

from gateway.initiative.plan import MAX_AGE_SECONDS, ROUND_GAP_SECONDS, SETTLE_SECONDS, plan
from gateway.initiative.store import Pending
from gateway.reach_policy import Verdict
from tests.gateway.initiative.harness import BASE, signal

ALLOWED = Verdict(True, True, None, "")


def held(reason, until=None):
    return Verdict(True, False, until, reason)


def item(key, *, age=0.0, urgent=False):
    return Pending(signal(key, urgent=urgent), BASE - age)


def decide(pending, normal=ALLOWED, urgent=ALLOWED, **kwargs):
    kwargs.setdefault("busy", False)
    return plan(pending, now=BASE, normal=normal, urgent=urgent, **kwargs)


def test_a_fresh_burst_waits_for_the_settle_time():
    assert decide([item("a", age=SETTLE_SECONDS - 1)]).wait == "settling"


def test_a_settled_burst_becomes_one_batch():
    result = decide([item("a", age=SETTLE_SECONDS + 1), item("b")])
    assert [p.signal.key for p in result.batch] == ["a", "b"]


def test_urgent_does_not_wait_to_settle():
    assert [p.signal.key for p in decide([item("a", urgent=True)]).batch] == ["a"]


def test_a_gap_holds_routine_news_and_lets_urgent_through_only_when_its_own_verdict_allows():
    gap = held("min_gap", BASE + 600)
    assert decide([item("a", age=500)], normal=gap).wait == "min_gap"
    assert [p.signal.key for p in decide([item("a", urgent=True), item("b", age=500)], normal=gap).batch] == ["a"]
    quiet = held("quiet_hours", BASE + 600)
    assert decide([item("a", urgent=True)], normal=quiet, urgent=quiet).wait == "quiet_hours"


def test_a_muted_or_disabled_domain_drops_everything():
    for reason in ("muted", "tier_off", "disabled"):
        assert decide([item("a"), item("b", urgent=True)], normal=held(reason), urgent=held(reason)).drop == ("a", "b")


def test_an_owner_who_is_busy_holds_even_urgent_news():
    assert decide([item("a", urgent=True)], busy=True).wait == "owner_busy"


def test_old_news_is_dropped_and_the_rest_continues():
    result = decide([item("old", age=MAX_AGE_SECONDS + 1), item("new", age=SETTLE_SECONDS + 1)])
    assert result.drop == ("old",) and [p.signal.key for p in result.batch] == ["new"]


def test_a_round_that_just_ended_holds_routine_news_but_never_urgent_news():
    recent = BASE - ROUND_GAP_SECONDS + 1
    assert decide([item("a", age=500)], last_round_at=recent).wait == "recent_round"
    assert decide([item("a", urgent=True)], last_round_at=recent).batch
    assert decide([item("a", age=500)], last_round_at=recent - 2).batch
