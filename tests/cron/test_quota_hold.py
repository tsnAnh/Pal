"""Provider quota windows park a cron job instead of re-firing into them (#89376;
ai-velho-oy/chairman#3).

Contract (cron/quota_hold.py): a failed run whose cause is a rate-limited ``AuthError`` with a
``retry after <N>s`` hint parks a recurring job's ``next_run_at`` past the window and stamps
``quota_hold_until``; the stale-error re-arm leaves a held job alone; a run that reaches the
model clears the marker. The hint is read only from the AuthError in the cause chain, never from
arbitrary failure text.
"""

import contextlib
import time
from datetime import datetime, timedelta, timezone, UTC
from unittest.mock import MagicMock, patch

import pytest

import cron.scheduler as sched
from cron import quota_hold as qh
from cron.jobs import (
    _job_is_stale_error_recurring, create_job, get_due_jobs, get_job, mark_job_run, update_job,
)
from hermes_cli.auth import CODEX_RATE_LIMITED_CODE, AuthError

QUOTA_MSG = "Codex provider quota exhausted (429); retry after 123518s. Credentials are still valid."


@pytest.fixture
def tmp_cron_home(tmp_path, monkeypatch):
    home = tmp_path / ".hermes"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    return home


def _quota_error() -> AuthError:
    return AuthError(QUOTA_MSG, provider="openai-codex", code=CODEX_RATE_LIMITED_CODE)


def test_hold_seconds_only_from_rate_limited_auth_error_in_cause_chain():
    """The scheduler wraps the resolve failure in a RuntimeError ``from`` the AuthError; the
    hint survives through the cause chain, and text alone (or a re-login AuthError) never
    parks a job."""
    try:
        raise RuntimeError(QUOTA_MSG) from _quota_error()
    except RuntimeError as wrapped:
        assert qh.hold_seconds_from_failure(wrapped) == 123518.0

    assert qh.hold_seconds_from_failure(RuntimeError(QUOTA_MSG)) is None
    assert qh.hold_seconds_from_failure(RuntimeError("HTTP 429: retry after 60s")) is None
    relogin = AuthError(QUOTA_MSG, provider="openai-codex", code="expired", relogin_required=True)
    assert qh.hold_seconds_from_failure(relogin) is None
    structured = AuthError("quota", code=CODEX_RATE_LIMITED_CODE, retry_after=900)
    assert qh.hold_seconds_from_failure(structured) == 900.0


def test_weekly_cron_retries_when_quota_recovers_before_next_occurrence(
    tmp_cron_home, monkeypatch,
):
    """A weekly fire blocked by a shorter quota window retries when the provider reopens;
    it is not silently deferred until the following week's natural occurrence."""
    now = datetime(2026, 9, 18, 12, 1, tzinfo=UTC)
    natural_next = datetime(2026, 9, 25, 12, 0, tzinfo=UTC)
    monkeypatch.setattr("cron.jobs._hermes_now", lambda: now)
    monkeypatch.setattr(qh, "_hermes_now", lambda: now)
    job = create_job("weekly digest", "0 12 * * 5")
    assert datetime.fromisoformat(job["next_run_at"]) == natural_next

    assert mark_job_run(
        job["id"], False, QUOTA_MSG, quota_hold_seconds=20 * 60 * 60,
        recover_consumed_fire=True,
    )

    held = get_job(job["id"])
    assert held is not None
    retry_at = datetime.fromisoformat(held["next_run_at"])
    assert retry_at == now + timedelta(hours=20, seconds=qh.HOLD_SLACK_SECONDS) < natural_next
    assert qh.is_recovery_fire(held, held["next_run_at"])
    edited = {**held, "schedule": {"kind": "cron", "expr": "0 9 * * *"}}
    assert not qh.is_recovery_fire(edited, edited["next_run_at"])

    monkeypatch.setattr("cron.jobs._hermes_now", lambda: retry_at + timedelta(seconds=1))
    assert job["id"] in {due["id"] for due in get_due_jobs()}


def test_recovery_fire_skips_dense_schedules_and_never_re_parks(monkeypatch):
    """Recovery is one attempt for sparse schedules only: an hourly job whose hold ends two
    minutes before :00 keeps its natural :00 (no off-lattice near-duplicate), and a job that is
    already the recovery fire (carries quota_hold_until) failing again is not re-parked."""
    now = datetime(2026, 9, 18, 12, 1, tzinfo=UTC)
    monkeypatch.setattr(qh, "_hermes_now", lambda: now)

    dense = {
        "schedule": {"kind": "cron", "expr": "0 * * * *"},
        "next_run_at": datetime(2026, 9, 18, 13, 0, tzinfo=UTC).isoformat(),
    }
    natural = dense["next_run_at"]
    assert not qh.plan_hold(dense, hold_seconds=57 * 60 - qh.HOLD_SLACK_SECONDS,
                            recover_consumed_fire=True)
    assert dense["next_run_at"] == natural
    assert qh.STATE_KEY not in dense

    held_again = {
        "schedule": {"kind": "cron", "expr": "0 12 * * 5"},
        "next_run_at": (now + timedelta(days=7)).isoformat(),
        qh.STATE_KEY: now.isoformat(),
        qh.SCHEDULE_EXPR_KEY: "0 12 * * 5",
    }
    natural = held_again["next_run_at"]
    assert not qh.plan_hold(held_again, hold_seconds=20 * 60 * 60, recover_consumed_fire=True)
    assert held_again["next_run_at"] == natural
    assert qh.STATE_KEY not in held_again


def _raise_quota(**_kw):
    raise _quota_error()


def _tick(job, home, deliveries, resolve, turn=None):
    """One real scheduler tick (preflight ON) with the provider resolver replaced by *resolve*; returns the
    stand-in for the run's store opener."""
    store_patch = (patch("persistence_assembly.open_persistence", return_value=MagicMock())
                   if turn is None else contextlib.nullcontext(MagicMock()))
    with patch("cron.scheduler._hermes_home", home), \
         patch("cron.scheduler_delivery._resolve_origin", return_value=None), \
         patch("hermes_cli.env_loader.load_hermes_dotenv"), \
         patch("hermes_cli.env_loader.reset_secret_source_cache"), \
         store_patch as open_store, \
         patch("tools.mcp_tool_discovery.discover_mcp_tools", return_value=[]), \
         patch("hermes_cli.runtime_provider.resolve_runtime_provider", side_effect=resolve), \
         patch("cron.delivery_queue.enqueue",
               side_effect=lambda execution_id, jb, content, **kw: (
                   deliveries.append(content), {"status": "pending"})[1]), \
         patch("run_agent.AIAgent") as agent_cls:
        if turn is None:
            agent_cls.return_value.run_conversation.side_effect = RuntimeError("model said no")
        else:
            agent_cls.return_value.run_conversation.return_value = turn
        sched.run_one_job(dict(job))
    return open_store


def test_quota_hold_parks_past_window_survives_stale_rearm_and_clears_on_model_reach(tmp_cron_home, cron_owner):
    """A 30-minute job whose provider resolve raises the Codex quota AuthError ('retry after
    123518s') is parked by the real scheduler tick: preflight lets the rate-limited AuthError
    through (it is not a missing credential), the one delivered alert carries the hold notice,
    and the job does not fire again inside the window (not even after the stale-error re-arm's
    cadence+grace). The marker clears once a run reaches the model."""
    # A real (non-local) lane: the alert rides the durable delivery queue, whose enqueue is the seam.
    (tmp_cron_home / "config.yaml").write_text(
        "platforms:\n  slack:\n    enabled: true\n    token: xoxb-test\n", encoding="utf-8")
    job = create_job("portfolio triage", "every 30m", deliver="slack:alerts")
    job_id = job["id"]
    now = datetime.now(UTC)
    deliveries: list = []

    open_store = _tick(get_job(job_id), tmp_cron_home, deliveries, _raise_quota)
    # The provider resolve fails before the run opens its store.
    open_store.assert_not_called()
    j = get_job(job_id)
    assert j["last_status"] == "error"
    assert len(deliveries) == 1, deliveries
    parked = datetime.fromisoformat(j["next_run_at"])
    assert parked - now >= timedelta(seconds=123518), "next_run_at must land past the window"
    assert j[qh.STATE_KEY] == j["next_run_at"]
    assert "_quota_hold_seconds" not in j

    # Two hours later the job looks like a wedged stale-error record (#62002) — the hold says
    # it is parked on purpose, so it is neither re-armed nor due.
    update_job(job_id, {"last_run_at": (now - timedelta(hours=2)).isoformat()})
    j = get_job(job_id)
    assert not _job_is_stale_error_recurring(j, j["schedule"], now)
    assert all(d["id"] != job_id for d in get_due_jobs())
    assert datetime.fromisoformat(get_job(job_id)["next_run_at"]) == parked

    # A run that reached the model (either outcome) clears the marker.
    assert mark_job_run(job_id, False, "RuntimeError: model said no")
    j = get_job(job_id)
    assert qh.STATE_KEY not in j
    assert datetime.fromisoformat(j["next_run_at"]) - now < timedelta(hours=1)

    # Editing the schedule recomputes next_run_at from the new cadence; the stale marker must
    # not linger on a record that is no longer parked where it says.
    assert mark_job_run(job_id, False, QUOTA_MSG, quota_hold_seconds=123518)
    assert qh.STATE_KEY in get_job(job_id)
    j = update_job(job_id, {"schedule": "every 15m"})
    assert qh.STATE_KEY not in j
    assert datetime.fromisoformat(j["next_run_at"]) - now < timedelta(hours=1)


WEEKLY_MSG = (
    "HTTP 429: Incomplete upstream response (first upstream attempt: status 429, capture incomplete, "
    "native retries denied: 0, upstream said: This request would exceed your account's rate limit. "
    "Please try again later.): You've hit your weekly limit · resets 6pm (Asia/Ho_Chi_Minh) "
    "(request_id=req_011)"
)


def _failed_turn(resets_in, *, reason="rate_limit", error=WEEKLY_MSG):
    result = {"failed": True, "completed": False, "error": error, "final_response": error,
              "failure_reason": reason}
    if resets_in is not None:
        result["failure_resets_at"] = time.time() + resets_in
    return result


def _raised_by(result):
    with pytest.raises(RuntimeError) as caught:
        sched._final_response_from_result(result, "j1", "weekly digest", MagicMock())
    return caught.value


def test_a_turn_that_failed_on_a_closed_plan_window_carries_the_reopen_time_to_the_hold():
    """The provider's own reset, stamped on the failed turn where the answer entered the agent, is
    what parks the job; the failure text stays what it was."""
    held = _raised_by(_failed_turn(5 * 3600))
    assert isinstance(held, qh.ProviderWindowClosed)
    assert str(held) == WEEKLY_MSG
    assert qh.hold_seconds_from_failure(held) == pytest.approx(5 * 3600, abs=5)
    try:
        raise RuntimeError("wrapped") from held
    except RuntimeError as wrapped:
        assert qh.hold_seconds_from_failure(wrapped) == pytest.approx(5 * 3600, abs=5)


@pytest.mark.parametrize("result", [
    _failed_turn(None),
    _failed_turn(45),
    _failed_turn(400 * 86400),
    _failed_turn(5 * 3600, reason="upstream_rate_limit"),
    _failed_turn(5 * 3600, reason="auth"),
    {**_failed_turn(None), "failure_resets_at": True},
    {**_failed_turn(None), "failure_resets_at": float("nan")},
    {**_failed_turn(None), "failure_resets_at": "tomorrow"},
])
def test_a_plain_429_or_an_implausible_reset_keeps_failing_without_a_hold(result):
    failure = _raised_by(result)
    assert not isinstance(failure, qh.ProviderWindowClosed)
    assert qh.hold_seconds_from_failure(failure) is None


def test_reset_wording_in_an_agents_own_output_never_parks_a_job():
    """Only a failed turn's stamped reset parks; the agent can quote the provider's sentence at will."""
    quoted = f"The report says: {WEEKLY_MSG}"
    assert qh.hold_seconds_from_failure(RuntimeError(quoted)) is None
    assert qh.hold_seconds_from_failure(RuntimeError(WEEKLY_MSG)) is None
    ok = {"final_response": quoted, "completed": True}
    assert sched._final_response_from_result(ok, "j1", "weekly digest", MagicMock()).startswith("The report says")
    failed_by_the_job_itself = {**_failed_turn(None), "failure_reason": "unknown", "error": quoted}
    assert qh.hold_seconds_from_failure(_raised_by(failed_by_the_job_itself)) is None


def test_the_alert_that_enters_a_hold_is_the_only_one_for_the_closed_window(tmp_cron_home):
    """A job held through a window gets one notice, without the provider's wording; its next scheduled
    fire that fails into the same closed window (the reset text named only a time of day) is silent."""
    job = create_job("weekly digest", "0 12 * * 5", name="digest", deliver="slack:alerts")
    job["_quota_hold_seconds"] = 5 * 3600

    def compose(j):
        return sched._compose_run_delivery(
            j, success=False, error=f"RuntimeError: {WEEKLY_MSG}", final_response="", output_file=None)[0]

    with patch("cron.scheduler._upsert_incident_for_failure", return_value=(False, None)):
        first = compose(dict(job))
        again = compose({**job, qh.STATE_KEY: "2026-12-03T18:00:00+07:00", "_scheduled_instant": "2026-12-03T11:00:00+00:00"})
        manual = compose({**job, qh.STATE_KEY: "2026-12-03T18:00:00+07:00"})
    assert "held through" in first
    assert "weekly limit" not in first and "req_011" not in first
    assert again == ""
    assert "held through" in manual


def test_a_weekly_limit_parks_the_job_once_and_a_refire_into_it_stays_quiet(tmp_cron_home, cron_owner):
    """The real scheduler path for a failed turn stamped with the provider's reset: the job is parked
    past it, the one alert says so without the provider's wording, and the scheduled fire that fails
    into the same window parks the job again and sends nothing."""
    (tmp_cron_home / "config.yaml").write_text(
        "platforms:\n  slack:\n    enabled: true\n    token: xoxb-test\n", encoding="utf-8")
    job = create_job("weekly digest", "every 30m", deliver="slack:alerts")
    job_id = job["id"]
    deliveries: list = []
    resolved = lambda **_kw: {"provider": "openrouter", "api_key": "k", "base_url": "https://x.test/v1",
                              "api_mode": "chat_completions"}

    _tick(get_job(job_id), tmp_cron_home, deliveries, resolved, turn=_failed_turn(5 * 3600))
    held = get_job(job_id)
    assert held["last_status"] == "error"
    assert datetime.fromisoformat(held["next_run_at"]) - datetime.now(UTC) >= timedelta(hours=5)
    assert held[qh.STATE_KEY] == held["next_run_at"]
    assert len(deliveries) == 1 and "held through" in deliveries[0]
    assert "weekly limit" not in deliveries[0] and "req_011" not in deliveries[0]

    refire = dict(held, _scheduled_instant=held["next_run_at"])
    _tick(refire, tmp_cron_home, deliveries, resolved, turn=_failed_turn(5 * 3600))
    assert len(deliveries) == 1, deliveries
    reparked = get_job(job_id)
    assert datetime.fromisoformat(reparked["next_run_at"]) - datetime.now(UTC) >= timedelta(hours=5)
    assert reparked[qh.STATE_KEY] == reparked["next_run_at"]
