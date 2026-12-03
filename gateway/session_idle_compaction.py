"""Compact a Bot Chat in the background once its prompt cache has expired.

A chat left alone past the cache's life pays for its whole transcript again on the next message. The
summary takes about a minute, so it is written while nobody waits, through ``session.mutate``'s own
``compress``: messages are admitted meanwhile and the commit is fenced against anything that landed.
"""
from __future__ import annotations

import asyncio
import logging
import time
import uuid
from dataclasses import dataclass
from typing import Any, Mapping, Optional

from gateway.session_authorities import owner_scope, serving_authorities
from gateway.session_bot_state import bot_chat_state
from gateway.session_contract import SessionRef
from gateway.session_persistence import authority_persistence
from persistence.core.errors import MUTATION_GUARD_REFUSALS, AuthorityRefusal

logger = logging.getLogger(__name__)

CHECK_SECONDS = 60
# A chat idle for longer than this past the limit is left as it is: a gateway that was down, or that
# just got the setting, must not summarize every old chat at once.
CATCH_UP_SECONDS = 3600
PRINCIPAL = "idle-compaction"


@dataclass(frozen=True)
class IdlePolicy:
    after_seconds: int
    worth_tokens: int

    @classmethod
    def from_config(cls, compression: Mapping[str, Any]) -> Optional[IdlePolicy]:
        after = int(compression.get("idle_compact_after_seconds") or 0)
        if not compression.get("enabled", True) or after <= 0:
            return None
        threshold = int(compression.get("threshold_tokens") or 150_000)
        return cls(after, int(threshold * float(compression.get("target_ratio") or 0.20)))

    def due(self, idle_seconds: float) -> bool:
        return self.after_seconds <= idle_seconds < self.after_seconds + CATCH_UP_SECONDS

    def worth(self, messages: list[dict[str, Any]]) -> bool:
        """A transcript that already starts from a summary needs as much new content again, or every
        idle hour would summarize the same summary."""
        from agent.model_metadata import estimate_messages_tokens_rough

        summarized = any(message.get("_compressed_summary") for message in messages)
        return estimate_messages_tokens_rough(messages) > self.worth_tokens * (2 if summarized else 1)


@dataclass(frozen=True)
class Candidate:
    ref: SessionRef
    last_request_at: float


def last_request_at(record: Any) -> Optional[float]:
    from agent.prompt_cache_clock import event_from_json

    if record is None:
        return None
    event = event_from_json(record.clock)
    times = [at for at in (event.sent_at if event else None, record.last_assistant_at) if at is not None]
    return float(max(times)) if times else None


def find_candidate(authority: Any, now: float) -> Optional[Candidate]:
    """The profile's Bot Chat when it is due and big enough. Blocking reads: run it off the loop."""
    from hermes_cli.config import load_config_readonly
    from persistence.conversation.messages import ConversationRequest
    from tools.bot_mode_probe import BOT_CHAT_TITLE

    with owner_scope(authority):
        policy = IdlePolicy.from_config(load_config_readonly().get("compression") or {})
    if policy is None:
        return None
    store = authority_persistence(authority)
    chat = store.sessions.get_by_title(BOT_CHAT_TITLE)
    if chat is None:
        return None
    # The receipt names the live segment: the root of a chat that was reset is a closed, older transcript.
    tip = store.lineage.tip(store.bindings.receipt(chat.session_id).current_target)
    touched = last_request_at(store.usage.prompt_cache_clock(tip))
    if touched is None or not policy.due(now - touched):
        return None
    rows = store.messages.read_conversation(tip, ConversationRequest(repair_alternation=True))
    if not policy.worth([row.as_openai_message() for row in rows]):
        return None
    return Candidate(SessionRef(authority.profile_id, chat.session_id), touched)


async def compact(authority: Any, ref: SessionRef) -> dict[str, Any]:
    from gateway.session_local_recovery import restore_local_session
    from gateway.session_mutations import write_mutation
    from gateway.session_retirement import touch_restored

    with owner_scope(authority, hydrate_secrets=True):
        if ref.session_id not in authority.sessions:
            restore_local_session(authority, ref.session_id)
            touch_restored(authority, ref.session_id)
        live = authority.sessions[ref.session_id]
        async with live.claim_gate:
            row = await asyncio.to_thread(authority_persistence(authority).sessions.get, ref.session_id)
            params = {"session_id": ref.session_id, "request_id": f"{PRINCIPAL}:{uuid.uuid4().hex}",
                      "expected_revision": row.runtime_revision, "expected_generation": row.runtime_generation,
                      "operation": "compress", "payload": {}}
            result = await write_mutation(authority, ref, params, None, principal_id=PRINCIPAL,
                                          commit_lock=live.mutation_lock)
        authority._schedule(ref)
    return result


async def compact_idle_chats(runner: Any, tried: dict[str, float], *, now: Optional[float] = None) -> int:
    """One pass over every served profile; *tried* keeps one attempt per idle stretch of a chat."""
    from gateway.session_runtime_workers import track_mutation

    done = 0
    for authority in serving_authorities(runner):
        try:
            found = await asyncio.to_thread(find_candidate, authority, time.time() if now is None else now)
            if found is None or tried.get(authority.profile_id) == found.last_request_at:
                continue
            if bot_chat_state(authority, found.ref.session_id) != "idle":
                continue
            tried[authority.profile_id] = found.last_request_at
            result = await asyncio.shield(track_mutation(authority, compact(authority, found.ref)))
        except (AuthorityRefusal, *MUTATION_GUARD_REFUSALS) as exc:
            logger.info("Idle compaction skipped: %s", getattr(exc, "reason", type(exc).__name__))
            continue
        except Exception:  # health: allow BLE001 -- one profile's store or summary model must not stop the others
            logger.warning("Idle compaction failed", exc_info=True)
            continue
        status = result.get("status") or "compacted"
        logger.info("Idle compaction: session=%s %s", found.ref.session_id, status)
        done += status == "compacted"
    return done


async def idle_compaction_watcher(runner: Any) -> None:
    from gateway.run_watchers import _interruptible_sleep

    tried: dict[str, float] = {}
    while runner._running:
        await _interruptible_sleep(runner, CHECK_SECONDS)
        if runner._running:
            await compact_idle_chats(runner, tried)
