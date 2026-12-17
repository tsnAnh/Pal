"""Tests for text message batching across all gateway adapters.

When a user sends a long message, the messaging client splits it at the
platform's character limit.  Each adapter should buffer rapid successive
text messages from the same session and aggregate them before dispatching.

Covers: Discord, shared-thread batching, and the adaptive delay logic for
Telegram and Feishu.
"""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from gateway.config import Platform, PlatformConfig
from gateway.platforms.base import SessionSource
from gateway.platforms.event import MessageEvent, MessageType
from tests.waiting import async_wait_until


# =====================================================================
# Helpers
# =====================================================================

def _make_event(
    text: str,
    platform: Platform,
    chat_id: str = "12345",
    msg_type: MessageType = MessageType.TEXT,
) -> MessageEvent:
    return MessageEvent(
        text=text,
        message_type=msg_type,
        source=SessionSource(platform=platform, chat_id=chat_id, chat_type="dm"),
    )


async def _wait_for_flush(adapter) -> None:
    await asyncio.wait_for(
        asyncio.gather(*adapter._pending_text_batch_tasks.values()), timeout=5.0
    )


# =====================================================================
# Discord text batching
# =====================================================================

def _make_discord_adapter():
    """Create a minimal DiscordAdapter for testing text batching."""
    from plugins.platforms.discord.adapter import DiscordAdapter

    config = PlatformConfig(enabled=True, token="test-token")
    adapter = object.__new__(DiscordAdapter)
    adapter._platform = adapter.platform = Platform.DISCORD
    adapter.config = config
    adapter._pending_text_batches = {}
    adapter._pending_text_batch_tasks = {}
    adapter._text_batch_delay_seconds = 0.1  # fast for tests
    adapter._text_batch_split_delay_seconds = 0.3  # fast for tests
    adapter._active_sessions = {}
    adapter._pending_messages = {}
    adapter._message_handler = AsyncMock()
    adapter.handle_message = AsyncMock()
    return adapter


class TestDiscordTextBatching:
    @pytest.mark.asyncio
    async def test_single_message_dispatched_after_delay(self):
        adapter = _make_discord_adapter()
        event = _make_event("hello world", Platform.DISCORD)

        adapter._enqueue_text_event(event)

        # Not dispatched yet
        adapter.handle_message.assert_not_called()

        await _wait_for_flush(adapter)

        adapter.handle_message.assert_called_once()
        dispatched = adapter.handle_message.call_args[0][0]
        assert dispatched.text == "hello world"

    @pytest.mark.asyncio
    async def test_split_messages_aggregated(self):
        """Two rapid messages from the same chat should be merged."""
        adapter = _make_discord_adapter()

        adapter._enqueue_text_event(_make_event("Part one of a long", Platform.DISCORD))
        await asyncio.sleep(0.02)
        adapter._enqueue_text_event(_make_event("message that was split.", Platform.DISCORD))

        adapter.handle_message.assert_not_called()

        await _wait_for_flush(adapter)

        adapter.handle_message.assert_called_once()
        text = adapter.handle_message.call_args[0][0].text
        assert "Part one" in text
        assert "split" in text


# =====================================================================
# Shared-thread text batching
# =====================================================================

class TestSharedThreadTextBatching:
    @pytest.mark.asyncio
    async def test_two_senders_in_shared_thread_never_share_a_batch(self):
        """A shared thread keys one session for every participant; a second sender's text inside
        the batch window is its own turn under its own source, not part of the first sender's."""
        adapter = _make_discord_adapter()

        adapter._enqueue_text_event(_thread_event("alice part one", "U_ALICE"))
        adapter._enqueue_text_event(_thread_event("bob text", "U_BOB"))
        assert len(adapter._pending_text_batches) == 2
        adapter._enqueue_text_event(_thread_event("alice part two", "U_ALICE"))

        assert await _dispatched_after_flush(adapter) == [
            ("U_ALICE", "alice part one\nalice part two"), ("U_BOB", "bob text")]

    @pytest.mark.asyncio
    async def test_same_sender_in_shared_thread_still_batches(self):
        adapter = _make_discord_adapter()

        adapter._enqueue_text_event(_thread_event("first part", "U_ALICE"))
        adapter._enqueue_text_event(_thread_event("second part", "U_ALICE"))

        assert await _dispatched_after_flush(adapter) == [("U_ALICE", "first part\nsecond part")]

    @pytest.mark.asyncio
    async def test_flushing_one_senders_batch_leaves_the_other_pending(self):
        """A caller that takes one sender's batch by its key gets that sender's text only; the other
        participant's batch keeps waiting (``/mute`` flushes every batch in the chat: test_chat_mute.py)."""
        adapter = _make_discord_adapter()
        alice, bob = _thread_event("alice text", "U_ALICE"), _thread_event("bob text", "U_BOB")
        adapter._enqueue_text_event(alice)
        adapter._enqueue_text_event(bob)

        await adapter._flush_text_batch_now(adapter._text_batch_key(bob))

        dispatched = [(call.args[0].source.user_id, call.args[0].text) for call in adapter.handle_message.call_args_list]
        assert dispatched == [("U_BOB", "bob text")]
        assert [event.text for event in adapter._pending_text_batches.values()] == ["alice text"]
        for task in adapter._pending_text_batch_tasks.values():
            task.cancel()

    @pytest.mark.asyncio
    async def test_key_override_without_sender_still_keeps_senders_apart(self):
        """An adapter whose own batch key omits the sender still never merges two senders."""
        adapter = _make_discord_adapter()
        adapter._text_batch_key = lambda event: "discord:room-1"

        adapter._enqueue_text_event(_thread_event("alice part one", "U_ALICE"))
        adapter._enqueue_text_event(_thread_event("bob text", "U_BOB"))
        adapter._enqueue_text_event(_thread_event("alice part two", "U_ALICE"))

        assert await _dispatched_after_flush(adapter) == [
            ("U_ALICE", "alice part one\nalice part two"), ("U_BOB", "bob text")]

    @pytest.mark.asyncio
    async def test_key_override_without_sender_keeps_a_senders_batch_whole_after_the_key_frees(self):
        """A sender batched beside another sender's batch keeps adding to that batch after the
        other one flushes, instead of starting a second batch for the same burst."""
        adapter = _make_discord_adapter()
        adapter._text_batch_key = lambda event: "shared-slot"

        adapter._enqueue_text_event(_thread_event("alice text", "U_ALICE"))
        adapter._enqueue_text_event(_thread_event("bob part one", "U_BOB"))
        await adapter._flush_text_batch_now("shared-slot")
        adapter._enqueue_text_event(_thread_event("bob part two", "U_BOB"))

        assert [(e.source.user_id, e.text) for e in adapter._pending_text_batches.values()] == [
            ("U_BOB", "bob part one\nbob part two")]
        assert await _dispatched_after_flush(adapter) == [
            ("U_ALICE", "alice text"), ("U_BOB", "bob part one\nbob part two")]

    @pytest.mark.asyncio
    async def test_key_override_never_joins_another_senders_batch_under_a_matching_key(self):
        """A key that spells another slot's alternate still never merges two senders' text."""
        adapter = _make_discord_adapter()
        adapter._text_batch_key = lambda event: (
            "k:from:U_BOB" if event.source.user_id == "U_CAROL" else "k")

        adapter._enqueue_text_event(_thread_event("alice text", "U_ALICE"))
        adapter._enqueue_text_event(_thread_event("carol text", "U_CAROL"))
        adapter._enqueue_text_event(_thread_event("bob text", "U_BOB"))

        assert await _dispatched_after_flush(adapter) == [
            ("U_ALICE", "alice text"), ("U_BOB", "bob text"), ("U_CAROL", "carol text")]

    @pytest.mark.asyncio
    async def test_same_sender_in_distinct_adapter_lanes_dispatches_separately(self):
        adapter = _make_discord_adapter()
        adapter._text_batch_key = lambda event: event.source.thread_id
        for lane in ("topic:from:alice", "topic"):
            event = _thread_event(lane, "alice")
            event.source.thread_id = lane
            adapter._enqueue_text_event(event)

        assert await _dispatched_after_flush(adapter) == [("alice", "topic"), ("alice", "topic:from:alice")]

    @pytest.mark.asyncio
    async def test_allowlisted_members_turn_never_carries_another_members_text(self, monkeypatch):
        """With only alice allowlisted, each flushed batch goes through the gateway's receive gate:
        alice's batch is admitted holding only her text, and bob's text reaches the gate as his own
        batch and is refused."""
        from gateway.run import GatewayRunner

        for var in ("DISCORD_ALLOW_ALL_USERS", "GATEWAY_ALLOW_ALL_USERS", "GATEWAY_ALLOWED_USERS"):
            monkeypatch.delenv(var, raising=False)
        monkeypatch.setenv("DISCORD_ALLOWED_USERS", "U_ALICE")
        runner = object.__new__(GatewayRunner)
        runner.pairing_store = SimpleNamespace(is_approved=lambda *_a, **_kw: False)
        runner._scale_to_zero_note_real_inbound = lambda: None

        async def _no_hook(event, source):
            return event
        runner._hm_pre_gateway_dispatch_hook = _no_hook
        adapter = _make_discord_adapter()
        gate_decisions = []

        async def _receive(event):
            admitted = await runner._hm_admit_event(event)
            gate_decisions.append((event.source.user_id, event.text, admitted is not None))
        adapter.handle_message = AsyncMock(side_effect=_receive)

        adapter._enqueue_text_event(_thread_event("alice part one", "U_ALICE"))
        adapter._enqueue_text_event(_thread_event("bob text", "U_BOB"))
        adapter._enqueue_text_event(_thread_event("alice part two", "U_ALICE"))
        await _dispatched_after_flush(adapter)

        assert sorted(gate_decisions) == [
            ("U_ALICE", "alice part one\nalice part two", True),
            ("U_BOB", "bob text", False)]


async def _dispatched_after_flush(adapter) -> list:
    """Wait until every pending batch flushed; return the dispatched (sender, text) pairs, sorted."""
    await async_wait_until(lambda: not adapter._pending_text_batches and not adapter._pending_text_batch_tasks,
                           what="text batches flushed")
    return sorted((call.args[0].source.user_id, call.args[0].text) for call in adapter.handle_message.call_args_list)


def _thread_event(text: str, user_id: str) -> MessageEvent:
    """A text event in one shared thread (``thread_sessions_per_user`` off, the default)."""
    return MessageEvent(text=text, message_type=MessageType.TEXT, source=SessionSource(
        platform=Platform.DISCORD, chat_id="room-1", chat_type="group",
        thread_id="thread-1", user_id=user_id))
