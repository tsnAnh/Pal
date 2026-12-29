"""Transport-only cron execution; output/delivery remain with the firing scheduler."""
import asyncio
import hashlib
import json
import logging
import uuid
from datetime import datetime, timedelta

from hermes_time import now as _now

DEFER_BOUND_SECONDS = 1800
DRAIN_REASON = 'runtime_draining'
CONNECTION_LOST_REASON = 'gateway_connection_lost'
DEFER_CAUSES = {DRAIN_REASON: 'gateway was draining',
                CONNECTION_LOST_REASON: 'the gateway connection was lost before the fire was sent'}
UNKNOWN_PAUSE_PREFIX = 'Cron execution unverified'
INTERRUPTED_BY_RESTART = 'gateway restart; not run again'
UNKNOWN_NOTICE_SECONDS = 3600
from typing import Any


class CronExecutionUnknown(RuntimeError):
    """The owner may have accepted this fire; never book it as failed or re-fire."""


class CronDeferred(RuntimeError):
    pass


def is_drain_refusal(exc):
    return DRAIN_REASON in (getattr(exc, 'reason', None), str(exc)) or getattr(exc, 'state', None) == 'draining'


def run_record(job_id, execution_id, scheduled, outcome, cause):
    line = f'{outcome}: {cause} (run {execution_id}, scheduled {scheduled or "unknown"})'
    return f'# Cron Job: {job_id} ({outcome.upper()})\n\n{line}\n', line


def held_for_replay(job_id, execution):
    """Whether the firer itself gave *execution* up as deferred or unverified and its admission journal still
    settles it: journal recovery runs or books that fire and tells the chat when it stays unknown for long."""
    error = str(execution.get('error') or '')
    return (any(cause in error for cause in (*DEFER_CAUSES.values(), UNKNOWN_PAUSE_PREFIX))
            and journal_path(job_id, str(execution['id'])).exists())


def settle_unverified_fire(job, execution_id, exc):
    from cron.executions import give_up_execution
    if isinstance(exc, CronDeferred):
        give_up_execution(execution_id, reason=str(exc))
        logging.getLogger('cron.scheduler').warning('Cron %s run %s deferred: %s', job['id'], execution_id, exc)
        return False
    from cron.jobs_error_text import sanitize_persisted_error
    reason = unknown_pause_reason(sanitize_persisted_error(str(exc)) or 'unverified admission')
    pause_for_unknown(job['id'], execution_id, reason)
    give_up_execution(execution_id, reason=reason)
    logging.getLogger('cron.scheduler').error('Cron %s paused with unverified admission: %s', job['id'], exc)
    return False


def job_executes_in_gateway(job: dict) -> bool:
    """Whether *job*'s work runs inside the gateway process via ``run_canonical_job``.

    Only script-only jobs (``no_agent=True``) execute inside an external worker process; every
    other job submits its turn back to the gateway over RPC, so a gateway restart ends the fire
    even when the observing worker owns its own transient systemd scope.
    """
    return not bool(job.get("no_agent"))


def external_worker_is_restart_safe(job: dict, dispatch_mode: str) -> bool:
    """True only when the worker owns its own scope AND executes *job* outside the gateway."""
    return dispatch_mode == "scoped" and not job_executes_in_gateway(job)


def external_worker_work_label(job: dict) -> str:
    """Log description of where an external worker's job actually executes."""
    return "gateway (a restart ends this fire)" if job_executes_in_gateway(job) else "worker"


def journal_path(job_id, request_id):
    from hermes_constants import get_hermes_home
    key = hashlib.sha256(json.dumps([job_id, request_id]).encode()).hexdigest()
    return get_hermes_home() / 'cron' / 'admissions' / (key + '.json')


def has_waiting_fire(job_id):
    """Whether a deferred fire of *job_id* (drain, lost connection) is unsettled. Each one is replayed
    outside the fire claim, so an event burst during a restart must not leave one per event."""
    from hermes_constants import get_hermes_home
    for journal in (get_hermes_home() / 'cron' / 'admissions').glob('*.json'):
        try:
            record = json.loads(journal.read_text(encoding='utf-8-sig'))
        except (OSError, ValueError):
            continue
        if record.get('deferred') and record['params']['job_id'] == job_id:
            return True
    return False


def unknown_pause_reason(detail):
    detail = str(detail)
    return detail if detail.startswith(UNKNOWN_PAUSE_PREFIX) else f'{UNKNOWN_PAUSE_PREFIX}; {detail}'


def replayable_completions(job_id, completions):
    """The recorded completion ids whose admission journal still exists: only journal recovery
    can replay a completion into ``mark_job_run``, so an id without one is a dead tombstone."""
    return [eid for eid in completions or () if journal_path(job_id, eid).exists()]


def pause_for_unknown(job_id, execution_id, reason):
    from cron.jobs import get_job, pause_job
    from utils import atomic_json_write
    journal = journal_path(job_id, execution_id)
    if not journal.exists():
        logging.getLogger('cron.scheduler').warning(
            'Cron %s run %s left no admission journal; nothing reached the owner, so the job is not paused',
            job_id, execution_id)
        return
    record = json.loads(journal.read_text(encoding='utf-8-sig'))
    if not record.get('pause_recorded'):
        record['pause_recorded'] = {'since': _now().isoformat()}
        atomic_json_write(journal, record, mode=0o600, fsync_dir=True)
    held = get_job(job_id)
    if held is not None and held.get('state') != 'paused':
        pause_job(job_id, reason=unknown_pause_reason(reason))


def _is_unknown_hold(job):
    return job.get('state') == 'paused' and str(job.get('paused_reason') or '').startswith(UNKNOWN_PAUSE_PREFIX)


def _hold_since(journal, record):
    held = record['pause_recorded']
    stamp = (held.get('since') or held.get('paused_at')) if isinstance(held, dict) else None
    return datetime.fromisoformat(stamp) if stamp else datetime.fromtimestamp(journal.stat().st_mtime).astimezone()


def _open_holds():
    from hermes_constants import get_hermes_home
    holds = {}
    unreadable = False
    for journal in sorted((get_hermes_home() / 'cron' / 'admissions').glob('*.json')):
        try:
            record = json.loads(journal.read_text(encoding='utf-8-sig'))
            if record.get('pause_recorded'):
                holds.setdefault(record['params']['job_id'], []).append((journal, record))
        except (OSError, ValueError, KeyError, TypeError):
            unreadable = True
            logging.getLogger(__name__).warning('Cron admission journal unreadable: %s', journal, exc_info=True)
    return holds, unreadable


def _notify_overdue_hold(job, runs):
    from cron import scheduler
    from cron.job_title import job_title
    from utils import atomic_json_write
    if any(record.get('notice_sent') for _, record in runs):
        return
    waited = _now() - min(_hold_since(journal, record) for journal, record in runs)
    if waited.total_seconds() < UNKNOWN_NOTICE_SECONDS:
        return
    minutes = max(1, round(waited.total_seconds() / 60))
    text = (f'{job_title(job)} is paused. A run of it was lost from view and its outcome is still unknown '
            f'after {minutes} min. It will not run again until the gateway reports how that run ended, '
            f'and then resumes by itself.')
    delivery_error, _ = scheduler._deliver_crash_failure(job, text, adapters=None, loop=None)
    if delivery_error:
        logging.getLogger(__name__).warning('Cron %s unknown-outcome notice not delivered: %s', job['id'], delivery_error)
        return
    stamp = _now().isoformat()
    for journal, record in runs:
        atomic_json_write(journal, dict(record, notice_sent=stamp), mode=0o600, fsync_dir=True)


def _any_unknown_hold():
    from cron.jobs import _normalize_job_record, load_jobs
    return any(_is_unknown_hold(_normalize_job_record(job)) for job in load_jobs())


def settle_unknown_holds(*, allow_notice=True):
    from cron.jobs import list_jobs, resume_job
    log = logging.getLogger(__name__)
    if not _any_unknown_hold():
        return
    holds, unreadable = _open_holds()
    for job in list_jobs(include_disabled=True):
        if not _is_unknown_hold(job):
            continue
        try:
            runs = holds.get(job['id'])
            if runs:
                if allow_notice:
                    _notify_overdue_hold(job, runs)
                continue
            if unreadable:
                log.warning('Cron %s stays paused: an admission journal is unreadable, so its run may still be unsettled', job['id'])
                continue
            resume_job(job['id'])
            log.info('Cron %s resumed: no run with an unknown outcome is left', job['id'])
        except ValueError:
            log.warning('Cron %s stays paused: a one-shot whose instant has passed needs its operator', job['id'])
        except Exception:
            log.warning('Cron %s unknown-outcome hold not settled', job['id'], exc_info=True)


def run_canonical_job(job, *, extra_prompt=None, cancel_event=None, execution_id=None, pregate=None, booked=None):
    """Admit and observe one agent fire.

    ``pregate()`` -> ``(early_result, prepared)``: the firer's gates (cron/scheduler_pregate.py), run
    only for a fresh identity and only once the owner receiving this submission affirms it consumes
    forwarded output (in-process owner, or ``consumes_prepared`` on this connection's ``recover``).
    An early result returns with nothing admitted; ``prepared`` rides the journal record, outside
    params. ``booked``: the result a finished ledger identity already booked; such an identity is
    only observed (its existing admission) and never submitted again."""
    from gateway.session_cron import owner_for_home, operation
    from hermes_cli.gateway_client import connect_gateway
    from hermes_constants import get_hermes_home
    from storage_user_copy import error_type_name
    from utils import atomic_json_write

    request_id = execution_id or job.get('execution_id')
    if not request_id:
        request_id = job['execution_id'] = uuid.uuid4().hex
    params = {'job_id': job['id'], 'request_id': request_id,
              'extra_prompt': extra_prompt}
    root = get_hermes_home() / 'cron' / 'admissions'
    journal = journal_path(params['job_id'], params['request_id'])
    record: dict[str, Any] = {'params': params, 'receipt': None}
    if journal.exists():
        record = json.loads(journal.read_text(encoding='utf-8-sig'))
        if record['params'] != params:
            raise CronExecutionUnknown('cron admission identity conflict')
    attempted = journal.exists()
    owner = owner_for_home(get_hermes_home())

    def write_journal():
        root.mkdir(parents=True, exist_ok=True)
        atomic_json_write(journal, record, mode=0o600, fsync_dir=True)

    async def save():
        # ``observe`` runs on the owner loop when this process owns the profile: the fsynced journal
        # write (file and directory) waits in a worker, and still completes before the next step.
        await asyncio.to_thread(write_journal)

    def gate(prepared_now):
        early, prepared = prepared_now
        if early is None:
            record['prepared'] = prepared
        return early

    async def defer(reason=DRAIN_REASON):
        held = record.get('deferred') or {}
        record['deferred'] = dict(held, reason=reason, since=held.get('since') or _now().isoformat())
        record['job'] = dict(job)
        if record.get('prepared'):
            # The replay runs outside this fire's claim; the monitor baseline still fences its change.
            record['prepared'] = dict(record['prepared'], claim_by=None)
        await save()
        raise CronDeferred(f'{DEFER_CAUSES[reason]}; fire stays pending under its run id')

    async def observe(call):
        nonlocal attempted, reached_owner
        if booked is not None:
            state = await call('recover', params)
            if state['status'] == 'missing':
                return tuple(record.get('refusal') or booked)
            return await poll(call, {'session_id': state['session_id'], 'admission_id': state['admission_id']})
        await save()
        attempted = reached_owner = True
        try:
            receipt = await call('submit', params)
        except Exception as exc:
            from hermes_cli.gateway_client import GatewayNotSent, GatewayRPCError
            if isinstance(exc, GatewayNotSent):
                await defer(CONNECTION_LOST_REASON)
            # A returned owner exception is definite; a transport disconnect is not. Even an
            # owner error after commit must retain the admitted identity, so verify its absence.
            if owner is not None or isinstance(exc, GatewayRPCError):
                state = await call('recover', params)
                if state['status'] == 'missing':
                    if is_drain_refusal(exc):
                        await defer()
                    error = f'{error_type_name(exc)}: {exc}'
                    result = [False, f'# Cron Job: {job["id"]} (FAILED)\n\n{error}\n', '', error]
                    record['refusal'] = result
                    record['job'] = dict(job)
                    await save()
                    return tuple(result)
                if state['status'] not in {'queued', 'started', 'terminal'}:
                    raise
                # Admitted before the answer was lost: observe it through the recovered receipt.
                receipt = {'session_id': state['session_id'], 'admission_id': state['admission_id']}
            else:
                raise
        record['receipt'] = receipt
        await save()
        return await poll(call, receipt)

    async def poll(call, receipt):
        delay, progress = .1, None
        while True:
            if cancel_event is not None and cancel_event.is_set():
                await call('cancel', receipt)
            state = await call('status', receipt)
            if state.get('progress_at') not in (None, progress):
                # The owner's agent is still working: refresh OUR ledger row (the owner's stamp is
                # fenced to the row's owner), once per owner stamp, so the stale-claim sweep measures
                # the run's silence. A wedged owner stops stamping and the sweep still fires.
                from cron.executions import touch_execution_progress
                progress = state['progress_at']
                await asyncio.to_thread(touch_execution_progress, request_id)
            if state['status'] == 'terminal':
                job.update(state.get('job_flags') or {})
                # The run's own session holds its answer; delivery names it (see _deliver_result).
                job['_run_session_id'] = receipt.get('session_id')
                return tuple(state['result'])
            if state['status'] == 'unknown':
                raise CronExecutionUnknown('unknown_execution: cron admission was not replayed')
            await asyncio.sleep(delay)
            delay = min(delay * 2, 2.0)

    reached_owner = False

    async def remote():
        from hermes_cli.gateway_client import GatewayClientError, GatewayRPCError
        probing = False
        try:
            async with connect_gateway() as client:
                async def call(op, data):
                    return await client.rpc('cron.' + op, **data)
                if pregate is not None and not attempted and booked is None:
                    # Negotiated on the connection that will receive the submission: an owner that does
                    # not affirm it reads forwarded output would run the gates again, so it gets none.
                    # A fresh nonce in a marker beside this journal; an owner that echoes it reads this journal.
                    marker, nonce = journal.with_suffix('.pregate'), uuid.uuid4().hex
                    marker.parent.mkdir(parents=True, exist_ok=True)
                    marker.write_text(nonce, encoding='utf-8')
                    probing = True
                    try:
                        probe = await call('recover', params)
                    finally:
                        marker.unlink(missing_ok=True)
                    probing = False
                    if probe.get('status') == 'missing' and probe.get('consumes_prepared') == nonce:
                        early = gate(await asyncio.to_thread(pregate))
                        if early is not None:
                            return tuple(early)
                return await observe(call)
        except CronDeferred:
            raise
        except Exception as exc:
            if reached_owner or booked is not None:
                raise
            if is_drain_refusal(exc):
                await defer()
            if probing and isinstance(exc, GatewayClientError) and not isinstance(exc, GatewayRPCError):
                await defer(CONNECTION_LOST_REASON)
            raise

    try:
        if owner is not None:
            authority, loop = owner
            try:
                current = asyncio.get_running_loop()
            except RuntimeError:
                current = None
            if current is loop:
                raise RuntimeError('cron synchronous execution must run off the owner event loop')
            if pregate is not None and not attempted and booked is None:
                early = gate(pregate())  # this process's own owner reads forwarded output
                if early is not None:
                    return tuple(early)
            return asyncio.run_coroutine_threadsafe(
                observe(lambda op, data: operation(authority, op, data)), loop).result()
        return asyncio.run(remote())
    except CronDeferred:
        raise
    except Exception as exc:
        if attempted:
            raise CronExecutionUnknown(f'Cron execution unverified; reconcile {journal}: {exc}') from exc
        from cron.unreachable_retry import never_reached_gateway
        if never_reached_gateway(exc):
            job['_model_unreachable'] = True
        error = f'{error_type_name(exc)}: {exc}'
        return False, f'# Cron Job: {job["id"]} (FAILED)\n\n{error}\n', '', error


def _defer_deadline(record, row, journal, job):
    held = (record.get('deferred') or {}).get('since') or (row or {}).get('claimed_at')
    since = datetime.fromisoformat(held) if held else datetime.fromtimestamp(journal.stat().st_mtime).astimezone()
    deadline = since + timedelta(seconds=DEFER_BOUND_SECONDS)
    from cron.jobs import _parse_aware
    slot = _parse_aware(job.get('next_run_at')) if job.get('schedule', {}).get('kind') in {'cron', 'interval'} else None
    return since, min(deadline, slot) if slot is not None and slot > since else deadline


def _submit_pending(params, owner, allow_connect):
    from gateway.session_cron import operation
    from hermes_cli.gateway_client import connect_gateway

    if owner is not None:
        return asyncio.run_coroutine_threadsafe(operation(owner[0], 'submit', params), owner[1]).result(timeout=60)
    if not allow_connect:
        return None

    async def remote():
        async with connect_gateway() as client:
            return await client.rpc('cron.submit', **params)
    return asyncio.run(remote())


def _resubmit_or_settle(journal, record, params, row, job, owner, allow_connect):
    from hermes_cli.gateway_client import GatewayClientError, GatewayRPCError
    from persistence.core.errors import AuthorityRefusal
    from utils import atomic_json_write

    now = _now()
    since, deadline = _defer_deadline(record, row, journal, job)
    cause = DEFER_CAUSES.get((record.get('deferred') or {}).get('reason'), 'the owner never admitted this fire')
    scheduled = (row or {}).get('scheduled_instant') or (row or {}).get('claimed_at')

    def terminal(outcome, detail):
        output, error = run_record(params['job_id'], params['request_id'], scheduled, outcome, detail)
        return {'status': 'terminal', 'job': job, 'result': [False, output, '', error]}

    if now >= deadline:
        minutes = max(1, round((now - since).total_seconds() / 60))
        return terminal('skipped', f'{cause} for {minutes} min')
    try:
        receipt = _submit_pending(params, owner, allow_connect)
    except (AuthorityRefusal, GatewayRPCError) as exc:
        if is_drain_refusal(exc):
            return None
        from storage_user_copy import error_type_name
        return terminal('failed', f'resubmit refused: {error_type_name(exc)}: {exc}')
    except (GatewayClientError, OSError, TimeoutError):
        return None
    if receipt is not None:
        record['receipt'] = receipt
        record['deferred'] = dict(record.get('deferred') or {}, retried_at=now.isoformat())
        atomic_json_write(journal, record, mode=0o600, fsync_dir=True)
        logging.getLogger(__name__).info('Cron fire %s of job %s submitted again after %s', params['request_id'],
                                         params['job_id'], cause)
    return None


def _retire_deleted_job(state, params, journal):
    """Retire the admission of a job deleted before its receipt was recovered, publishing nothing.

    The live tail refuses a deleted job's output and delivery through its fire-claim fence, and
    lets them through only for a run that removed its own record (``self_removal_delivery_allowed``,
    a marker local to that run). Recovery fences on no claim and is never that run, so a missing
    record means the operator deleted the job: saving would re-create the output directory
    ``remove_job`` deleted and delivering would announce a job that no longer exists."""
    from cron.executions import recover_receipted_execution
    from cron.jobs import get_job
    if state['status'] not in {'missing', 'terminal'} or get_job(params['job_id']) is not None:
        return False
    if state['status'] == 'terminal':
        recover_receipted_execution(params['request_id'], params['job_id'], success=False,
                                    error='Cron job removed before its result was recovered')
    journal.unlink(missing_ok=True)
    return True


def reconcile_pending(*, allow_connect=True):
    """Observe prepared fires; never submit missing or interrupted work.

    With allow_connect=False, a headless tick leaves durable receipts for the next
    live owner instead of ensuring or spawning a gateway.
    """
    from gateway.session_cron import owner_for_home, operation
    from hermes_constants import get_hermes_home
    from hermes_cli.gateway_client import connect_gateway
    from cron.executions import FIRER_FINISHED_STATES, execution_owner_live, get_execution
    from cron.jobs import get_job
    from cron.scheduler import (_RunDelivery, _FireOwnership, _apply_agent_failure_marker,
                                _fire_secret_scope, _save_compose_deliver)
    from cron.scheduler_bookkeeping import fail_empty_response, finish_completed_run
    from utils import atomic_json_write
    root = get_hermes_home() / 'cron' / 'admissions'
    for journal in sorted(root.glob('*.json')):
        try:
            record = json.loads(journal.read_text(encoding='utf-8-sig'))
            params = record['params']
            if journal != journal_path(params['job_id'], params['request_id']):
                raise ValueError('cron journal identity conflict')
            if execution_owner_live(params['request_id'], params['job_id']):
                # Its firer (this process included) still owns the row and its tail: re-saving the
                # output or re-marking the job on every tick would duplicate its side effects.
                continue
            row = get_execution(params['request_id'])
            if row is not None and row['job_id'] == params['job_id'] and row['status'] in FIRER_FINISHED_STATES:
                # The firer booked this attempt's terminal outcome itself (ownership lost, shutdown
                # interrupt, a crashed tail): the receipt is not a result to save or deliver again.
                journal.unlink(missing_ok=True)
                continue
            if 'refusal' in record:
                state = {'status': 'terminal', 'result': record['refusal'], 'job': record['job']}
            else:
                owner = owner_for_home(get_hermes_home())
                if owner is None and not allow_connect:
                    continue
                async def observe():
                    if owner is not None:
                        return await operation(owner[0], 'recover', params)
                    async with connect_gateway() as client:
                        return await client.rpc('cron.recover', **params)
                if owner is not None:
                    state = asyncio.run_coroutine_threadsafe(observe(), owner[1]).result(timeout=20)
                else:
                    state = asyncio.run(observe())
            if _retire_deleted_job(state, params, journal):
                continue
            if state['status'] == 'missing':
                # Never admitted (a drain refused it, or the firer died before its submit): resubmitted
                # under the same run id until its bound, then booked skipped. Only ``unknown`` pauses.
                current = get_job(params['job_id'])
                if current is None:
                    journal.unlink(missing_ok=True)
                    continue
                state = _resubmit_or_settle(journal, record, params, row, current, owner, allow_connect)
                if state is None:
                    continue
            if state['status'] != 'terminal':
                if state['status'] == 'unknown' and not record.get('pause_recorded'):
                    pause_for_unknown(params['job_id'], params['request_id'],
                                      'Canonical cron unknown; no automatic re-execution')
                continue
            success, output, answer, error = state['result']
            job = dict(state['job'], **(state.get('job_flags') or {}))
            job['execution_id'] = params['request_id']
            job['_run_session_id'] = state.get('session_id')
            # The same result verdicts as the ordinary tail: an agent-declared [CRON_FAILURE] and a
            # blank answer are failures, whichever process books them.
            success, error, declared = _apply_agent_failure_marker(job, success, error, answer)
            delivery = _RunDelivery(job, success, error, agent_declared=declared)
            # The canonical receipt supplies the result; a dead scheduler's fire claim does not
            # authorize replay and must not prevent finishing its durable bookkeeping.
            fence = _FireOwnership(dict(job, fire_claim=None))
            with _fire_secret_scope():
                _save_compose_deliver(delivery, fence, answer, output, adapters=None, loop=None,
                                     verbose=False, execution_token=None)
                fail_empty_response(delivery, answer)
            finish_completed_run(delivery, None, params['request_id'], recovered=True)
        except Exception:
            logging.getLogger(__name__).warning('Cron receipt recovery deferred: %s', journal, exc_info=True)
    settle_unknown_holds(allow_notice=allow_connect)
