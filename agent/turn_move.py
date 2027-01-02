"""Moves a running turn off its chat session onto a session of its own, so the chat can start its next turn.

The turn keeps its thread, agent, open tool calls and history; only where it is stored changes.
"""

import contextlib
import logging
import threading
from dataclasses import dataclass
from typing import Any, Optional

from agent.agent_init_session import agent_interface
from agent.context_compressor import _DB_PERSISTED_MARKER
from agent.message_metadata import DB_ROW_SNAPSHOT
from agent.session_persistence import _db_flush_row, _new_message, _persist_lock
from agent.stream_delivery import is_writing_text
from agent.subagents.sessions import SUBAGENT_ID_KEY
from agent.transcript_repair import sync_flushed_message_markers
from agent.turn_facade_lease import LEASE_TTL_SECONDS
from persistence.conversation.messages import NewMessage
from persistence.conversation.sessions import NewSession
from session_rules.turns import _is_ephemeral_scaffolding

logger = logging.getLogger(__name__)

_LEASE_PATIENCE_S = 2.0
_CHAT_ROW_FIELDS = frozenset({"_row_id", DB_ROW_SNAPSHOT, _DB_PERSISTED_MARKER})


@dataclass(frozen=True)
class MoveRefused:
    """``retry`` is True when the turn can become movable while it runs."""

    reason: str
    retry: bool = False
    compressing: bool = False


@dataclass(frozen=True)
class MovedTurn:
    session_id: str
    from_session_id: str


def blocks_move(agent: Any) -> Optional[MoveRefused]:
    """Why this turn cannot move now, read without a lock; None when a move is worth trying."""
    if agent.api_mode == "codex_app_server":
        return MoveRefused("its provider process owns the conversation")
    if agent._persist_disabled or agent_interface(agent) is None:
        return MoveRefused("its session is not stored by this gateway")
    if agent._interrupt_requested:
        return MoveRefused("it is stopping")
    if vars(agent).get("_compression_commit_fence_stack"):
        return MoveRefused("its context is being compressed", retry=True, compressing=True)
    if agent._active_turn_lease is None:
        return MoveRefused("it has not started", retry=True)
    if agent._executing_tools or vars(agent).get("_compression_parked"):
        return None
    if is_writing_text(agent):
        return MoveRefused("it is writing its answer", retry=True)
    if not agent._model_request_active.is_set():
        return MoveRefused("it is between steps", retry=True)
    return None


def _open_call_ids(messages: list) -> list[tuple[str, str]]:
    """``(id, tool name)`` of the calls the newest assistant row made that have no result yet."""
    answered = set()
    for message in reversed(messages):
        if message.get("role") == "tool":
            answered.add(message.get("tool_call_id"))
            continue
        return [(call["id"], (call.get("function") or {}).get("name") or "")
                for call in message.get("tool_calls") or () if call.get("id") not in answered]
    return []


def _closing_rows(messages: list, job_id: str) -> list[NewMessage]:
    note = f"This request is still being worked on in background job {job_id}. Its result arrives here when it is done."
    rows = [NewMessage(role="tool", content=note, tool_name=name, tool_call_id=call_id, display_kind="hidden")
            for call_id, name in _open_call_ids(messages)]
    return [*rows, NewMessage(role="assistant", content=note, display_kind="hidden")]


def _is_current_list(agent: Any, messages: list) -> bool:
    flushed = agent._db_flush_scan_prefix
    return not flushed or (len(messages) >= len(flushed) and messages[len(flushed) - 1] is flushed[-1])


def _bind_compressor(agent: Any) -> None:
    from agent.conversation_compression import context_engine_persistence, context_engine_session_db
    engine = agent.context_compressor
    if not hasattr(engine, "bind_session_state"):
        return
    try:
        engine.bind_session_state(context_engine_session_db(agent, agent._session_db), agent.session_id,
                                  **context_engine_persistence(engine.bind_session_state, agent.persistence))
    except Exception:  # health: allow BLE001 -- a plugin engine's failure must not undo a finished move
        logger.warning("context engine did not follow a moved turn to %s", agent.session_id, exc_info=True)


def move_turn(agent: Any, *, session_id: str, job_id: str, subagent_id: str) -> MovedTurn | MoveRefused:
    """Store the rest of *agent*'s running turn in the new session *session_id* and free its chat session.

    The rows that close the turn in the chat session are the commit point: before them every failure
    leaves the turn where it was. Runs off the turn's own thread.
    """
    # Compression registers its fence under this lock, so none can start while the turn moves.
    fence_lock = vars(agent).setdefault("_compression_commit_fence_lock", threading.RLock())
    with fence_lock, _persist_lock(agent):
        if (refused := blocks_move(agent)) is not None:
            return refused
        messages, lease = agent._session_messages, agent._active_turn_lease
        # A turn waiting on its compression holds the list itself, and its history may not be stamped yet.
        parked = vars(agent).get("_compression_parked")
        if not messages or not (parked or _is_current_list(agent, messages)):
            return MoveRefused("its messages are not stored yet", retry=True)
        asked_at = agent._persist_user_message_idx
        history = messages[:asked_at] if parked and isinstance(asked_at, int) else None
        if agent._flush_messages_to_session_db(messages, history) is not True:
            return MoveRefused("its messages could not be stored")
        return _move_locked(agent, messages, lease, session_id=session_id, job_id=job_id, subagent_id=subagent_id)


def _move_locked(agent, messages, lease, *, session_id, job_id, subagent_id):
    store, chat_session = agent_interface(agent), agent.session_id
    holder = lease.holder
    guard = {"turn_lease_holder": holder, "turn_lease_ttl_seconds": LEASE_TTL_SECONDS}
    live = [m for m in messages if isinstance(m, dict) and not _is_ephemeral_scaffolding(m)]
    index = agent._persist_user_message_idx
    asked = messages[index] if isinstance(index, int) and 0 <= index < len(messages) else None
    rows = [_db_flush_row(agent, {k: v for k, v in m.items() if k not in _CHAT_ROW_FIELDS}, m is asked) for m in live]
    try:
        chat = store.sessions.get(chat_session)
        config = {**(agent._session_row_model_config() or {}), "_delegate_from": chat_session, SUBAGENT_ID_KEY: subagent_id}
        store.sessions.create(NewSession(
            session_id=session_id, source="subagent", model=agent.model, cwd=chat.cwd if chat else None,
            parent_session_id=chat_session, model_config=config, system_prompt=agent._cached_system_prompt))
        if not store.coordination.try_acquire_turn_lease(
                session_id=session_id, holder=holder, ttl_seconds=LEASE_TTL_SECONDS, patience_s=_LEASE_PATIENCE_S):
            raise RuntimeError("the new session's lease is taken")
        result = store.messages.append_batch(session_id, [_new_message(row) for row in rows], **guard)
        store.messages.append_batch(chat_session, _closing_rows(live, job_id), **guard)
    except Exception as exc:  # health: allow BLE001 -- any store failure leaves the turn in its chat session
        logger.warning("turn of %s stays in its chat: %s", chat_session, exc)
        with contextlib.suppress(Exception):
            store.coordination.release_turn_lease(session_id=session_id, holder=holder)
            store.sessions.delete(session_id)
        return MoveRefused(f"it could not be stored on its own ({type(exc).__name__})")
    for row, outcome in zip(rows, result.outcomes):
        row.update((key, value) for key, value in outcome.as_row_annotation().items() if value is not None)
    sync_flushed_message_markers(live, rows)
    with lease.rebinding(session_id):
        agent.session_id = session_id
    agent._parent_session_id, agent._session_db_created = chat_session, True
    agent._session_init_model_config = config
    agent._flushed_db_message_ids, agent._db_flush_scan_prefix = set(), None
    _bind_compressor(agent)
    return MovedTurn(session_id, chat_session)

