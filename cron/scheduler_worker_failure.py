"""Job-level visibility for a recovered, acknowledged worker death."""

from cron.cancellation import RUNTIME_STOPPING
from cron.scheduler_authority import DEFER_CAUSES, INTERRUPTED_BY_RESTART, held_for_replay


def record_unknown_worker_outcome(
    job: dict, *, error=None, adapters=None, loop=None
) -> bool:
    """Project only this fire's uncertain outcome, without retrying its side effects.

    A terminal ledger row alone does not retire the job claim or notify its owner.
    Fence the notice and bookkeeping together so recovery cannot overwrite a newer
    fire or duplicate a failure the worker already recorded.
    """
    from cron import scheduler
    from cron.unreachable_retry import is_retry_run

    execution = scheduler.get_execution(str(job["execution_id"]))
    if not execution or execution.get("status") != "unknown":
        return False
    if held_for_replay(job["id"], execution):
        return True
    claim = job.get("fire_claim")
    owner = str(claim.get("by") or "") if isinstance(claim, dict) else ""
    if not owner:
        return False
    with scheduler.fire_claim_fence(job["id"], expected_owner=owner) as owns_claim:
        if not owns_claim:
            return True
        error = error or execution["error"]
        scheduler.logger.error("Job '%s': %s", job["id"], error)
        scope_tokens = scheduler._install_fire_secret_scope()
        delivery_error = None
        try:
            delivery_error, _ = scheduler._deliver_crash_failure(
                job, error, adapters=adapters, loop=loop
            )
        finally:
            scheduler._reset_fire_secret_scope(scope_tokens)
            scheduler.mark_job_run(
                job["id"],
                False,
                error,
                delivery_error=delivery_error,
                expected_fire_owner=owner,
                # A ladder re-run's occurrence already counted toward repeat.
                **({"ladder_rung": True} if is_retry_run(job) else {}),
            )
    return True


_RESTART_CAUSES = (
    *DEFER_CAUSES.values(), RUNTIME_STOPPING, INTERRUPTED_BY_RESTART,
    "Gateway connection failed", "Gateway connection timed out")
QUIET_RESTART_FAILURES = 2


def restart_took_the_run(job: dict, error: str) -> bool:
    """Whether a recurring job lost this run to a gateway restart or a dropped connection, not to its own
    fault: its next slot runs anyway, so the chat hears of it only once it keeps happening. A worker that
    died mid-run is one of these only while its gateway was stopping; otherwise what it already did is
    unknown and it is told at once."""
    if (job.get("schedule") or {}).get("kind") not in {"cron", "interval"}:
        return False
    if int(job.get("failure_streak") or 0) >= QUIET_RESTART_FAILURES:
        return False
    return any(cause in str(error or "") for cause in _RESTART_CAUSES)


def gateway_stopping(home) -> bool:
    """Whether the gateway of profile ``home`` running in THIS process has begun to stop.

    The stop closes the gateway's RPC socket first, so a worker polling it loses its connection and
    exits at once, long before the gateway finishes; the process that spawned the worker is the one
    that observes the exit, so its own admission gate is the evidence of the stop.
    """
    from gateway.session_cron import owner_for_home

    owner = owner_for_home(home)
    return owner is not None and owner[0].gate_refusal() is not None


def external_worker_exited_reason(returncode: int | None, *, stopping: bool = False) -> str:
    """Cause for an attempt whose restart-safe worker this process watched exit.

    The generic dead-owner sweep can only say the owner vanished, so it names a
    scheduler restart — but this waiter never lost its scheduler: it handed the
    attempt to the external worker and then saw that worker exit with this status.
    The run is still ``unknown`` rather than ``failed`` (whether side effects ran is
    still unknown); only the cause becomes truthful (#128509).
    """
    reason = (
        f"Restart-safe cron worker exited with status {returncode} after adopting this "
        "execution, without writing a durable terminal state; whether side effects ran "
        "is unknown."
    )
    return f"{reason} It exited while {RUNTIME_STOPPING}." if stopping else reason
