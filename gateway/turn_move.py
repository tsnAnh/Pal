"""Lets a person's message start its own turn while an earlier turn of the chat still works.

The running turn leaves the chat as a background job of the delegation ledger, with its thread, agent,
open tool calls, prompts and permissions; its result comes back the way every background job's does.
"""

import asyncio
import logging
import threading
import time
import uuid
from concurrent.futures import Future
from datetime import datetime
from typing import Any, Callable, Optional

from agent.async_utils import safe_schedule_threadsafe
from agent.compaction.compression_yield import give_way, resume
from agent.interrupt_compat import request_hard_interrupt
from agent.subagents import registry
from agent.subagents.background import MOVED_TURN_ROLE, add_running_job, withdraw_running_job
from agent.subagents.batch import _batch_progress_token, _resolve_async_session_key
from agent.turn_move import MovedTurn, MoveRefused, blocks_move, move_turn
from gateway.config import Platform
from gateway.run_loop_acceptance import (
    complete_moved_tick, hold_moved_tick, leave_loop_notice, loop_tick_id, release_moved_tick,
)
from gateway.session_absorb import MOVING_PLATFORMS, is_bot_chat, is_owner_input
from gateway.session_operator import is_viewer_input
from gateway.session_persistence import authority_persistence
from gateway.session_results import execution_result
from tools import mcp_action_gate, outbound_send_grant
from tools.send_rules import turn_order

logger = logging.getLogger(__name__)

_POLL_S = 0.05
_GOAL_CHARS = 400
_PRESENTATION_CALLBACKS = ("tool_progress_callback", "tool_start_callback", "tool_complete_callback",
                           "stream_delta_callback", "interim_assistant_callback", "background_review_callback")


def defer_compaction(runner: Any, session_key: str, until: Any) -> None:
    """Keep the chat's next turns from compressing until *until* (a future) is done: a person waits for them."""
    pending = runner._session_state(session_key).conversation.compaction_deferred_by
    pending[:] = [work for work in pending if not work.done()] + [until]


def compaction_deferred(runner: Any, session_key: str) -> bool:
    if (state := runner._peek_session_state(session_key)) is None:
        return False
    return any(not work.done() for work in state.conversation.compaction_deferred_by)


async def person_waits(authority: Any, session_id: str) -> bool:
    """Whether a person's message is queued for a chat that gives way to it."""
    live = authority.sessions.get(session_id)
    if live is None or live.source is None or live.source.platform not in MOVING_PLATFORMS:
        return False
    rows = await authority_persistence(authority).aio.admissions.list(session_id=session_id)
    if not any(row.status == "queued" and _typed_by_person(
            {"request_id": row.request_id, "payload": row.payload}) for row in rows):
        return False
    return live.source.platform is not Platform.LOCAL or await is_bot_chat(authority, session_id)


async def hold_claims(authority: Any, live: Any, session_id: str, work: asyncio.Task) -> Any:
    """Await *work* holding the chat's claim gate, which is let go once a person waits behind it.

    Only for work that keeps rows appended beside it, as a watermark-fenced compaction does.
    """
    try:
        async with live.claim_gate:
            while not work.done() and not await person_waits(authority, session_id):
                await asyncio.wait({work}, timeout=_POLL_S)
        return await work
    finally:
        work.cancel()


def moved_result() -> dict[str, Any]:
    """The chat turn's own result once its work left: it ended well and has nothing to say."""
    return {"final_response": "", "messages": [], "api_calls": 0, "completed": True, "silenced": True}


def _typed_by_person(row: dict) -> bool:
    payload = row["payload"]
    if (native := payload.get("native_text_v1")) is not None:
        return not (native.get("automation") or native["event"].get("machine_turn") or native["source"].get("is_bot"))
    return is_viewer_input(row) and is_owner_input(payload) and payload.get("finite") is not True


class TurnMover:
    """The one place that decides, for one running turn, between ending in the chat and leaving it."""

    def __init__(self, runner: Any, ctx: Any, execution_owner: Optional[tuple]):
        self._runner, self._ctx, self._owner = runner, ctx, execution_owner
        self._lock = threading.Lock()
        self._closed = False
        self._logged: Optional[str] = None
        self._finished: Future = Future()
        self._subagent_id = f"sa-{uuid.uuid4().hex[:8]}"
        self._started_at = time.time()
        self._agent: Any = None
        self._scope = ""
        self._order: Any = None
        self._job_id = ""
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._loop_claim: Optional[str] = None
        self._tick: Optional[str] = None
        current = ctx._run_still_current
        ctx._run_still_current = lambda: ctx.moved is None and current()

    def refusal(self) -> Optional[str]:
        """Why this turn can never leave, or None."""
        if self._runner._draining:
            return "the gateway is stopping"
        if self._owner is None:
            return "it is not one of this gateway's own chat turns"
        if self._ctx.source.platform not in MOVING_PLATFORMS:
            return "this chat keeps its busy_input_mode"
        agent = self._ctx.agent_holder[0]
        refused = None if agent is None else blocks_move(agent)
        return refused.reason if refused is not None and not refused.retry else None

    async def begin(self, turn: Any) -> None:
        """Take *turn*'s slot; a person's message queued behind it before it started makes it leave as well."""
        turn.mover, self._loop = self, asyncio.get_running_loop()
        if not self._ctx._interrupt_depth:  # a follow-up runs under the opener's event and is not its tick
            self._loop_claim = loop_tick_id(turn.event)
            self._tick = self._loop_claim or (self._ctx.session_key if self._ctx.scheduled_heartbeat else None)
        if await self._person_waits():
            turn.move_wanted.set()

    def left_chat(self, response: dict[str, Any]) -> dict[str, Any]:
        """Settle the chat's side of a turn that left: its open stream closes and its admission ends silent."""
        if (consumer := self._ctx.stream_consumer_holder[0]) is not None:
            consumer.finish()
        if (captured := execution_result.get()) is not None:
            captured["result"] = response
        return {**response, "left_chat": True}

    async def _person_waits(self) -> bool:
        """Whether a person's message was already queued behind this turn when it started."""
        if self.refusal() is not None:
            return False
        authority, session_id, _generation = self._owner
        return await person_waits(authority, session_id)

    async def wait(self, worker_task: asyncio.Future, wanted: asyncio.Event, timeout: float) -> bool:
        """Wait up to *timeout* for the turn to end or leave; True once it left the chat."""
        deadline = time.monotonic() + timeout
        if not wanted.is_set():
            wake = asyncio.ensure_future(wanted.wait())
            try:
                await asyncio.wait({worker_task, wake}, timeout=timeout, return_when=asyncio.FIRST_COMPLETED)
            finally:
                wake.cancel()
        while wanted.is_set() and not worker_task.done():
            outcome = await asyncio.to_thread(self._move)
            if isinstance(outcome, MovedTurn):
                logger.info("Turn of %s left its chat as %s", self._ctx.session_key, outcome.session_id)
                return True
            if outcome.reason != self._logged:
                self._logged = outcome.reason
                logger.info("Running turn of %s stays in its chat%s: %s", self._ctx.session_key,
                            " for now" if outcome.retry else "", outcome.reason)
            if not outcome.retry:
                wanted.clear()
                if (agent := self._ctx.agent_holder[0]) is not None:
                    resume(agent)
            if time.monotonic() >= deadline:
                return False
            await asyncio.wait({worker_task}, timeout=_POLL_S)
        return False

    def _move(self) -> MovedTurn | MoveRefused:
        with self._lock:
            agent = self._ctx.agent_holder[0]
            if self._closed or agent is None or self._ctx.prompt_lease is None:
                return MoveRefused("it is starting or ending", retry=True)
            if (reason := self.refusal()) is not None:
                return MoveRefused(reason)
            if (refused := blocks_move(agent)) is not None:
                if refused.compressing:
                    give_way(agent)
                return refused
            self._agent = agent
            job = self._dispatch(agent)
            if job["status"] != "dispatched":
                return MoveRefused(job["error"])
            job_id = job["delegation_id"]
            outcome = move_turn(agent, session_id=f"{datetime.now():%Y%m%d_%H%M%S}_{uuid.uuid4().hex[:6]}",
                                job_id=self._subagent_id, subagent_id=self._subagent_id)
            if isinstance(outcome, MoveRefused):
                withdraw_running_job(job_id)
                self._finished.set_result({})
                self._finished = Future()
                return outcome
            self._ctx.moved = outcome.session_id
            if (summarizing := vars(agent).get("_compression_settled")) is not None:
                defer_compaction(self._runner, self._ctx.session_key, summarizing)
            self._leave_chat(agent, job_id, outcome)
            resume(agent)
            return outcome

    def _goal(self) -> str:
        text = " ".join(str(self._ctx.typed_message or self._ctx.message or "").split())
        return text if len(text) <= _GOAL_CHARS else text[:_GOAL_CHARS - 3] + "..."

    def _dispatch(self, agent: Any) -> dict:
        session_key, ui_session_id = _resolve_async_session_key(agent, "")
        finished = self._finished
        return add_running_job(
            goal=self._goal(), context=None, toolsets=None, role=MOVED_TURN_ROLE, model=agent.model,
            session_key=session_key, parent_session_id=agent.session_id, runner=finished.result,
            origin_ui_session_id=ui_session_id, interrupt_fn=lambda: request_hard_interrupt(agent, "Stopped"),
            progress_fn=lambda: _batch_progress_token([agent]))

    def _leave_chat(self, agent: Any, job_id: str, moved: MovedTurn) -> None:
        ctx, session_key = self._ctx, self._ctx.session_key
        self._job_id = job_id
        if self._tick:
            hold_moved_tick(self._tick, job_id)
        for name in _PRESENTATION_CALLBACKS:
            setattr(agent, name, None)
        agent.thinking_progress = False
        agent.compaction_deferred = None  # the job compresses its own session
        agent._delegation_unit_id = job_id
        self._scope = ctx.prompt_lease.enter_job(self._subagent_id)
        outbound_send_grant.hand_over(session_key, self._scope)
        mcp_action_gate.hand_over(session_key, self._scope)
        authority, session_id, generation = self._owner
        live = authority.sessions[session_id]
        self._order = turn_order.detach(live)
        live.controls.moved.add(generation)
        registry._register_subagent({
            "subagent_id": self._subagent_id, "parent_id": None, "depth": 0, "goal": self._goal(),
            "goal_preview": self._goal(), "delegation_id": job_id, "model": agent.model,
            "started_at": self._started_at, "status": "running", "tool_count": 0, "agent": agent,
            "owner_agent_session_id": moved.from_session_id, "moved_turn": True, "send_order": self._order})
        self._runner._forget_cached_agent(session_key, agent)

    def close(self) -> bool:
        """The turn's work is done: no move starts any more. True when it already left the chat."""
        with self._lock:
            self._closed = True
            return self._ctx.moved is not None

    def running(self, run_sync: Callable[[], Any]) -> Callable[[], Any]:
        def run():
            result, error = None, None
            try:
                result = run_sync()
                return result
            except BaseException as exc:
                error = exc
                raise
            finally:
                if self.close():
                    self._finish(result, error)
        return run

    def _finish(self, result: Any, error: Optional[BaseException]) -> None:
        agent, result, missed = self._agent, result if isinstance(result, dict) else {}, None
        try:
            missed = registry._close_subagent_steering(self._subagent_id, agent)
            registry._unregister_subagent(self._subagent_id, agent=agent)
            authority, session_id, generation = self._owner
            live = authority.sessions.get(session_id)
            if live is not None:
                live.controls.moved.discard(generation)
                live.controls.snapshot(session_id, authority.executing.get(session_id))
            if self._order is not None:
                self._order.withdraw()
            outbound_send_grant.clear_session(self._scope)
            mcp_action_gate.clear_session(self._scope)
            agent.persistence.sessions.end(agent.session_id, "agent_close")
            self._runner._release_evicted_agent_soft(agent)
        finally:
            job = self._job_result(result, error, missed)
            self._settle_tick(job, result)
            self._finished.set_result(job)

    def _settle_tick(self, job: dict, result: dict) -> None:
        if self._tick is None:
            return
        try:
            notice = complete_moved_tick(
                self._loop_claim, str(result.get("final_response") or "") if job["status"] == "completed" else "",
            ) if self._loop_claim else ""
        except Exception:  # health: allow BLE001 -- the job's report must still go out
            logger.warning("The tick of %s could not be completed", self._ctx.session_key, exc_info=True)
            notice = ""
        finally:
            release_moved_tick(self._tick)
        if job["silenced"]:
            safe_schedule_threadsafe(self._show_loop(notice), self._loop, logger=logger)
        elif notice:
            leave_loop_notice(self._job_id, notice)

    async def _show_loop(self, notice: str) -> None:
        if notice:
            await self._runner._send_goal_status_notice(self._ctx.source, notice)
        await self._runner._publish_local_control(self._ctx.source, only_if_present=True)

    def _silent(self, result: dict) -> bool:
        ctx, runner = self._ctx, self._runner
        if result.get("media") or not runner._is_intentional_silence(result, result.get("final_response") or ""):
            return False
        try:
            return runner._silence_allowed_for_source(
                ctx.source, ctx.persist_user_display_kind, ctx.reply_expected, result)
        except Exception:  # health: allow BLE001 -- a job that cannot tell reports, it never hangs
            logger.warning("Could not tell whether %s may stay silent", ctx.session_key, exc_info=True)
            return False

    def _job_result(self, result: dict, error: Optional[BaseException], missed: Optional[str]) -> dict:
        failed = error is not None or bool(result.get("failed"))
        status = "interrupted" if result.get("interrupted") else "failed" if failed else "completed"
        summary = str(result.get("final_response") or "").strip()
        if missed:
            summary = f"{summary}\n\nNot read before it finished: {missed}".strip()
        return {
            "silenced": status == "completed" and not missed and self._silent(result),
            "status": status, "summary": summary or None, "media": result.get("media") or "", "api_calls": result.get("api_calls", 0),
            "error": f"{type(error).__name__}: {error}" if error is not None else result.get("error"),
            "exit_reason": status, "duration_seconds": round(time.time() - self._started_at, 2)}
