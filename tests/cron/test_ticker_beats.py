"""The multiplex ticker writes a profile's status markers only when they say something new.

A healthy idle profile used to get an atomic rewrite of ``ticker_heartbeat`` and ``ticker_last_success``
plus an unlink of ``ticker_last_error`` every cycle. Now the heartbeat refreshes inside the staleness
bound of ``hermes cron status``, and a changed outcome (a failing tick, a recovery) lands the same cycle.
"""
from __future__ import annotations

import threading
from unittest.mock import patch

from cron.ticker_beats import HEARTBEAT_REFRESH_SECONDS, TickerBeats
from tests.waiting import wait_until


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_a_coalesced_heartbeat_still_reads_as_a_live_ticker():
    from cron.jobs import TICKER_INTERVAL_SECONDS
    from hermes_cli.cron import _ticker_age_is_fresh

    assert _ticker_age_is_fresh(HEARTBEAT_REFRESH_SECONDS + TICKER_INTERVAL_SECONDS)


def test_beats_are_due_on_first_sight_a_changed_outcome_and_an_expired_window():
    clock = FakeClock()
    beats = TickerBeats(refresh_s=90.0, clock=clock)
    assert beats.due("a", True, None)
    beats.stamp("a", True, None)

    clock.now += 60
    assert not beats.due("a", True, None)
    assert beats.due("a", False, "RuntimeError: boom")
    assert beats.due("b", True, None)

    clock.now += 30
    assert beats.due("a", True, None)


def test_error_marker_is_only_suspected_after_a_failure_or_before_the_first_beat():
    beats = TickerBeats(refresh_s=90.0, clock=FakeClock())
    assert beats.may_hold_error_marker("a")
    beats.stamp("a", True, None)
    assert not beats.may_hold_error_marker("a")
    beats.stamp("a", False, "RuntimeError: boom")
    assert beats.may_hold_error_marker("a")


def test_a_home_that_left_the_cycle_beats_again_when_it_returns():
    beats = TickerBeats(refresh_s=90.0, clock=FakeClock())
    beats.stamp("a", True, None)
    beats.stamp("b", True, None)
    beats.retain(["b"])
    assert beats.due("a", True, None)
    assert not beats.due("b", True, None)


def run_cycles(tmp_path, cycles: int, fails_in: dict[int, str]):
    from cron.jobs import record_ticker_heartbeat as real_heartbeat
    from cron.scheduler_provider import InProcessCronScheduler

    quiet, flaky = tmp_path / "quiet", tmp_path / "flaky"
    for home in (quiet, flaky):
        (home / "cron").mkdir(parents=True)
    calls = {"quiet": 0, "flaky": 0}
    heartbeats: list[dict] = []
    flaky_error_seen_at_cycle_start: dict[int, bool] = {}
    stop = threading.Event()

    def tick(*args, **kwargs):
        from hermes_constants import get_hermes_home
        home = get_hermes_home()
        name = home.name
        calls[name] += 1
        cycle = calls[name]
        if name == "quiet":
            flaky_error_seen_at_cycle_start[cycle] = (flaky / "cron" / "ticker_last_error").exists()
            if cycle == cycles:
                stop.set()
        if name == "flaky" and cycle in fails_in:
            raise RuntimeError(fails_in[cycle])
        return 0

    def spy_heartbeat(**kwargs):
        heartbeats.append(kwargs)
        return real_heartbeat(**kwargs)

    scheduler = InProcessCronScheduler()
    with patch("cron.scheduler.tick", side_effect=tick), patch("cron.jobs.record_ticker_heartbeat", spy_heartbeat):
        thread = threading.Thread(
            target=scheduler.start, args=(stop,),
            kwargs={"interval": 0, "profile_homes": [("quiet", quiet), ("flaky", flaky)]}, daemon=True)
        thread.start()
        wait_until(lambda: not thread.is_alive() or stop.is_set(), what="ticker ran its cycles")
        thread.join(timeout=10)
    assert not thread.is_alive()
    loop_beats = [beat for beat in heartbeats if "success" in beat]
    return loop_beats, flaky_error_seen_at_cycle_start, quiet, flaky


def test_healthy_idle_cycles_write_one_heartbeat_per_profile(tmp_path):
    loop_beats, _, quiet, flaky = run_cycles(tmp_path, cycles=6, fails_in={})

    assert loop_beats == [{"success": True}, {"success": True}]
    assert (quiet / "cron" / "ticker_last_success").exists()
    assert (flaky / "cron" / "ticker_last_success").exists()


def test_a_failing_tick_and_its_recovery_reach_the_markers_in_the_same_cycle(tmp_path):
    loop_beats, error_seen, _, flaky = run_cycles(tmp_path, cycles=6, fails_in={3: "RuntimeError: boom"})

    assert error_seen[3] is False
    assert error_seen[4] is True
    assert error_seen[5] is False
    assert error_seen[6] is False
    assert [beat["success"] for beat in loop_beats] == [True, True, False, True]
    assert not (flaky / "cron" / "ticker_last_error").exists()


def test_a_tick_that_keeps_failing_the_same_way_is_not_rewritten_every_cycle(tmp_path):
    loop_beats, error_seen, _, flaky = run_cycles(
        tmp_path, cycles=4, fails_in={2: "RuntimeError: boom", 3: "RuntimeError: boom", 4: "RuntimeError: boom"})

    assert [beat["success"] for beat in loop_beats] == [True, True, False]
    assert error_seen[3] is True and error_seen[4] is True
    assert (flaky / "cron" / "ticker_last_error").read_text().splitlines()[1] == "RuntimeError: RuntimeError: boom"
