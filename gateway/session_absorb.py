import asyncio
import contextvars
import logging
import time
from dataclasses import dataclass
from functools import partial
from typing import Any, Literal, Optional

from gateway import send_stats
from gateway.config import Platform
from gateway.session_managed_worker import managed_policy
from gateway.session_persistence import authority_persistence
from gateway.session_queued_controls import (
    _deliver_and_notify, _latch, _receiving_agent, _register, _unregister, runs_alone, steer_blocker,
)
from persistence.authority.vocabulary import STEERING
from persistence.core.errors import AuthorityRefusal
from tools.context import YieldReason

logger = logging.getLogger(__name__)

MOVING_PLATFORMS = frozenset({Platform.LOCAL, Platform.SLACK, Platform.DISCORD})

Outcome = Literal['absorbed', 'idle', 'no_agent', 'missed']


@dataclass(frozen=True)
class Transfer:
    outcome: Outcome
    committed: Any = None
    fresh: bool = False


def _admission(authority, admission_id) -> Optional[dict]:
    from gateway.session_authority import admission_row
    return admission_row(authority_persistence(authority).admissions.get(admission_id=admission_id))


def is_owner_input(payload) -> bool:
    return 'local_operator_v1' not in payload and not (payload.get('turn_author') or {}).get('is_bot')


async def is_bot_chat(authority, session_id) -> bool:
    from bots.roster_probe import BOT_CHAT_TITLE, is_bot_mode_managed
    store = authority_persistence(authority)
    if store.sessions.get_title(session_id) != BOT_CHAT_TITLE:
        return False
    return await asyncio.to_thread(is_bot_mode_managed, store.scope.profile_dir)


def can_leave(runner: Any, session_key: str) -> bool:
    """Whether the turn running under *session_key* gives way to a person's message by leaving the chat."""
    state = runner._peek_session_state(session_key)
    return state is not None and state.turn.mover is not None and state.turn.mover.refusal() is None


def request_move(runner: Any, session_key: str) -> Optional[str]:
    """Ask the turn running under *session_key* to leave the chat; the reason when it never can."""
    from gateway.run import _AGENT_PENDING_SENTINEL
    state = runner._peek_session_state(session_key)
    if state is None or state.turn.agent is None:
        return None
    if state.turn.mover is not None:
        refused = state.turn.mover.refusal()
    else:
        refused = None if state.turn.agent is _AGENT_PENDING_SENTINEL else "nothing here can move its agent"
    if refused is not None:
        logger.info("Running turn of %s stays in its chat: %s", session_key, refused)
        return refused
    state.turn.move_wanted.set()
    return None


async def absorb_into_running_turn(authority, ref, admission_id, text, *, reason: Optional[YieldReason],
                                   latch: bool = False, generation: Optional[int] = None, connection=None,
                                   yield_goal: bool = False) -> Transfer:
    handle = authority._handle(ref)
    if handle.execution_state != 'running' or generation not in (None, handle.execution_generation):
        return Transfer('idle')
    session_id, generation = ref.session_id, handle.execution_generation
    live = authority.sessions[session_id]
    with live.event_stream.lock:
        agent = _receiving_agent(authority, session_id, generation)
        if agent is None and not (latch and _awaiting_agent(authority, ref, generation)):
            return Transfer('no_agent')
        _register(authority, session_id, generation, admission_id)
    from gateway.session_runtime_workers import tracked_write
    admissions = authority_persistence(authority).admissions
    try:
        committed, fresh = await tracked_write(authority, partial(
            admissions.steer, epoch=authority.epoch, admission_id=admission_id, generation=generation))
    except AuthorityRefusal:
        with live.event_stream.lock:
            _unregister(authority, session_id, generation, admission_id)
        raise
    newly_delivered = False
    if fresh:
        with live.event_stream.lock:
            agent = agent or _receiving_agent(authority, session_id, generation)
            if agent is not None:
                delivered, newly_delivered = _deliver_and_notify(
                    authority, ref, generation, agent, admission_id, text, connection, yield_goal, reason)
            else:
                delivered = _awaiting_agent(authority, ref, generation)
                if delivered:
                    _latch(authority, session_id, generation, admission_id, text)
        if not delivered:
            await tracked_write(authority, partial(admissions.revert_steer, epoch=authority.epoch,
                                                   admission_id=admission_id, generation=generation))
            with live.event_stream.lock:
                _unregister(authority, session_id, generation, admission_id)
            authority._publish_pending(ref)
            authority._schedule(ref)
            return Transfer('missed')
        authority._publish_pending(ref)
    return Transfer('absorbed', committed, newly_delivered)


def _awaiting_agent(authority, ref, generation) -> bool:
    from gateway.session_busy_controls import adopts_owner_agent
    return (authority.executing.get(ref.session_id) == generation
            and authority.adopted.get(ref.session_id, (None, None))[0] != generation
            and adopts_owner_agent(authority, ref))


async def absorb_owner_input(authority, ref, admission_id, payload) -> Optional[str]:
    started = time.monotonic()
    status, why = await _absorb_owner_input(authority, ref, admission_id, payload)
    asyncio.get_running_loop().run_in_executor(
        None, contextvars.copy_context().run, send_stats.admitted, admission_id, status, why,
        (time.monotonic() - started) * 1000)
    return status


async def _absorb_owner_input(authority, ref, admission_id, payload) -> tuple[Optional[str], str]:
    """``(status, why)``: the disposition ``prompt.submit`` reports and the gate that decided it."""
    if not is_owner_input(payload):
        return None, 'operator'
    if not await is_bot_chat(authority, ref.session_id):
        return None, 'not_bot_chat'
    row = _admission(authority, admission_id)
    if row['status'] != 'queued':
        return ('steered' if row['outcome'] in (STEERING, 'steered') else 'turn'), 'not_queued'
    state = authority._handle(ref).execution_state
    if state != 'running':
        return ('turn' if state == 'idle' else 'queued'), state
    if managed_policy(authority, ref) is None and row['payload'].get('finite') is not True:
        from gateway.session_detached import running_key
        live = authority.sessions[ref.session_id]
        if request_move(authority.runner, running_key(authority.runner, live.route, ref.session_id)) is None:
            return 'turn', 'moving'
    if (blocker := steer_blocker(authority, row, any_source=True)) is not None:
        return 'queued', f'not_steerable:{blocker}'
    if runs_alone(row['payload']):
        return 'queued', 'runs_alone'
    try:
        transfer = await absorb_into_running_turn(authority, ref, admission_id, row['payload']['text'],
                                                  reason=YieldReason.OWNER_MESSAGE, latch=True)
    except AuthorityRefusal as refusal:
        return 'queued', refusal.reason
    return ('steered' if transfer.outcome == 'absorbed' else 'queued'), transfer.outcome
