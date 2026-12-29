"""A turn whose request the provider refuses while a summary runs beside it."""

import asyncio
import logging

import pytest

from tests.fakes.busy_chat import CHATS
from tests.fakes.compacting_chat import (
    SlowSummary, answered_within_two_seconds, asked_rows, compacting_chat, filled, overflows_once, pressure,
    work_survives_compaction,
)
from tests.fakes.fake_llm_provider import Text, ToolCall
from tests.waiting import async_wait_until

pytestmark = pytest.mark.usefixtures("authority_cwd_in_tmp")


async def _answer_a_message_too_big_for_the_window(chat, summary, caplog):
    """The message's first request is refused, and the summary is let go only once its turn waits for it or ends."""
    chat.script["how are you"] = overflows_once(lambda asked, since: Text("re: how are you"))
    await chat.say("how are you")
    await async_wait_until(lambda: "waits for the summary" in caplog.text or chat.replies, timeout=30,
                           what="the refused turn to wait or end")
    summary.release.set()
    await chat.reply("re: how are you", timeout=30)


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", CHATS)
async def test_a_message_too_big_for_the_window_during_manual_compression_is_answered(
        monkeypatch, tmp_path, platform, caplog):
    caplog.set_level(logging.INFO, logger="agent.compaction.compression_yield")
    async with compacting_chat(monkeypatch, tmp_path, platform) as chat:
        summary = SlowSummary(chat, held_calls=1)
        await filled(chat)
        compressing = asyncio.ensure_future(chat.compress())
        await summary.started(chat)
        try:
            await _answer_a_message_too_big_for_the_window(chat, summary, caplog)
        finally:
            summary.release.set()
        await compressing
        await chat.quiet()
        assert asked_rows(chat).count("how are you") == 1
        assert not [text for text in chat.replies if "retry" in text.lower()]


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", CHATS)
async def test_a_message_too_big_for_the_window_during_pre_turn_hygiene_is_answered(
        monkeypatch, tmp_path, platform, caplog):
    caplog.set_level(logging.INFO, logger="agent.compaction.compression_yield")
    async with compacting_chat(monkeypatch, tmp_path, platform, hard_limit=8) as chat:
        summary = SlowSummary(chat, held_calls=1)
        await filled(chat)
        work_survives_compaction(chat, "alpha")
        await chat.say("work alpha")
        await summary.started(chat)
        try:
            await _answer_a_message_too_big_for_the_window(chat, summary, caplog)
        finally:
            summary.release.set()
        chat.finish("alpha")
        await chat.reply("report: alpha finished")
        await chat.quiet()
        assert asked_rows(chat).count("how are you") == 1
        assert not [text for text in chat.replies if "retry" in text.lower()]


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", CHATS)
async def test_a_message_behind_a_turn_waiting_for_the_summary_is_answered_at_once(
        monkeypatch, tmp_path, platform, caplog):
    caplog.set_level(logging.INFO, logger="agent.compaction.compression_yield")
    async with compacting_chat(monkeypatch, tmp_path, platform, hard_limit=8) as chat:
        summary = SlowSummary(chat, held_calls=1)
        await filled(chat)
        work_survives_compaction(chat, "alpha")
        await chat.say("work alpha")
        await summary.started(chat)
        chat.script["how are you"] = overflows_once(lambda asked, since: Text("re: how are you"))
        try:
            await chat.say("how are you")
            await async_wait_until(lambda: "waits for the summary" in caplog.text, timeout=30, what="the refused turn")
            await answered_within_two_seconds(chat, "and you")
            await chat.reply("report: re: how are you", timeout=30)
        finally:
            summary.release.set()
        chat.finish("alpha")
        await chat.reply("report: alpha finished")
        await chat.quiet()
        assert [asked_rows(chat).count(text) for text in ("how are you", "and you")] == [1, 1]


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", CHATS)
async def test_tool_rounds_beside_a_held_summary_leave_overflow_recovery_its_attempts(monkeypatch, tmp_path, platform):
    async with compacting_chat(monkeypatch, tmp_path, platform) as chat:
        summary = SlowSummary(chat, held_calls=2)
        await filled(chat)
        work_survives_compaction(chat, "alpha")
        chat.script["work alpha"] = overflows_once(chat.script["work alpha"])
        rounds, overflowed = [], []
        refuse = overflows_once(lambda asked, since: Text("beta finished"))

        def overflow(asked, since):
            overflowed.append(True)
            return refuse(asked, since)

        def beta(asked, since):
            if len(rounds) < 4:
                rounds.append(True)
                return ToolCall("terminal", {"command": f"echo round-{len(rounds)}", "timeout": 30})
            return overflow(asked, since)

        chat.script["work beta"] = beta
        chat.model.prompt_tokens_fn = lambda body: (
            100_000 if "round-" in str(body["messages"]) and len(rounds) <= 4 and not overflowed else 100)
        chat.finish("alpha")
        await chat.say("work alpha")
        await summary.started(chat)
        try:
            await chat.say("work beta")
            await chat.reply("beta finished")
        finally:
            summary.release.set()
        await chat.reply("report: alpha finished")
        await chat.quiet()
        assert len(summary.asked) > 2
        assert chat.replies[-2:] == ["beta finished", "report: alpha finished"]
        assert not [text for text in chat.replies if "reset" in text.lower() or "too long" in text.lower()]


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", CHATS)
async def test_the_chat_compresses_again_once_the_moved_turns_summary_is_in(monkeypatch, tmp_path, platform):
    async with compacting_chat(monkeypatch, tmp_path, platform) as chat:
        summary = SlowSummary(chat, held_calls=1)
        await filled(chat)
        work_survives_compaction(chat, "alpha")
        chat.script["work alpha"] = overflows_once(chat.script["work alpha"])
        await chat.say("work alpha")
        await summary.started(chat)
        pressure(chat, "how are you")
        try:
            await answered_within_two_seconds(chat)
        finally:
            summary.release.set()
        await chat.working("alpha")
        await chat.idle()
        before = len(summary.asked)
        await chat.say("and you")
        await chat.reply("re: and you")
        assert len(summary.asked) > before and chat.moved()
        chat.finish("alpha")
        await chat.reply("report: alpha finished")
