"""A Run now that reaches a gateway still starting waits for its live adapters, and is counted as gateway
work while it is being claimed.

Adapters are published into ``runner.adapters`` only after their ``connect()`` returns, so a run claimed
earlier would have no live transport to deliver on.
"""

import threading
import time

import pytest

from cron.scheduler_provider import CronScheduler
from gateway import cron_fire
from gateway.platforms import api_server_fire_startup
from gateway.run_shutdown import GatewayShutdownMixin


class _Provider(CronScheduler):
    def __init__(self):
        self.claimed: list[str] = []
        self.claiming = threading.Event()
        self.release_claim = threading.Event()
        self.release_claim.set()
        self.fired = threading.Event()
        self.fired_with = None

    @property
    def name(self):
        return "probe"

    def start(self, stop_event, **kw):
        pass

    def claim_fire(self, job_id, *, force=False, manual=False, occurrence=None):
        self.claimed.append(job_id)
        self.claiming.set()
        self.release_claim.wait(5)
        return {"id": job_id, "execution_id": "e1"}

    def fire_claimed(self, claimed_job, *, adapters=None, loop=None, cancel_event=None):
        self.fired_with = adapters
        self.fired.set()
        return True


class _Runner:
    """``entered`` is set the first time the gate reads ``_running``, so a test changes the runner only
    once the verb is actually waiting."""

    def __init__(self, provider, *, started: bool):
        self._cron_provider = provider
        self._draining = False
        self._external_drain_active = False
        self._primary_profile_name = "default"
        self.adapters: dict = {}
        self._profile_adapters: dict = {}
        self._profile_bot_platforms: dict = {}
        self.started = started
        self.entered = threading.Event()

    @property
    def _running(self):
        self.entered.set()
        return self.started


def _run_now(runner, during=None):
    handler = cron_fire.cron_run_now_verb(runner, None)
    answers: list = []
    worker = threading.Thread(target=lambda: answers.append(handler({"job_id": "job-1"})), daemon=True)
    worker.start()
    if during is not None:
        during()
    worker.join(10)
    assert answers, "run-now did not answer"
    return answers[0]


def test_run_during_startup_waits_and_receives_the_live_adapters():
    provider = _Provider()
    runner = _Runner(provider, started=False)
    relay = object()

    def finish_startup():
        assert runner.entered.wait(10)
        runner.adapters["relay"] = relay
        runner.started = True

    answer = _run_now(runner, finish_startup)

    assert answer["status"] == 202 and answer["body"]["claimed"] is True
    assert provider.fired.wait(5)
    assert provider.fired_with.get("relay") is relay


def test_run_is_never_claimed_when_startup_does_not_finish(monkeypatch):
    monkeypatch.setattr(cron_fire, "FIRE_STARTUP_WAIT_SECONDS", 0.2)
    provider = _Provider()

    answer = _run_now(_Runner(provider, started=False))

    assert answer["status"] == 503 and answer["body"]["error"] == "gateway unreachable; retry"
    assert provider.claimed == [] and not provider.fired.is_set()


@pytest.mark.parametrize("starts", [False, True], ids=["drains-mid-boot", "finishes-starting-into-a-drain"])
def test_a_draining_gateway_refuses_without_the_full_wait(monkeypatch, starts):
    monkeypatch.setattr(cron_fire, "FIRE_STARTUP_WAIT_SECONDS", 30.0)
    provider = _Provider()
    runner = _Runner(provider, started=False)

    def drain():
        assert runner.entered.wait(10)
        runner._draining = True
        runner.started = starts

    assert _run_now(runner, drain)["status"] == 503
    assert provider.claimed == [] and not provider.fired.is_set()
    assert api_server_fire_startup.startup_verdict(runner) is False


def test_a_run_being_claimed_counts_as_gateway_work_until_it_ends():
    """A drain reads cron work from ``_running_cron_job_count``; a run is invisible to cron's running
    registry until its (possibly slow) claim returns."""
    provider = _Provider()
    provider.release_claim.clear()
    seen = {}

    def while_claiming():
        assert provider.claiming.wait(5)
        seen["claiming"] = GatewayShutdownMixin._running_cron_job_count()
        provider.release_claim.set()

    assert _run_now(_Runner(provider, started=True), while_claiming)["status"] == 202
    assert provider.fired.wait(5)
    assert seen["claiming"] == 1
    for _ in range(50):
        if GatewayShutdownMixin._running_cron_job_count() == 0:
            break
        time.sleep(0.05)
    assert GatewayShutdownMixin._running_cron_job_count() == 0
