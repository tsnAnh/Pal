"""A person's message is answered at once while the chat's context is being compressed."""

import asyncio
import time

import pytest

from gateway.config import Platform
from tests.fakes.busy_chat import CHATS, MESSAGING, text_of
from tests.fakes.compacting_chat import (
    SlowSummary, answered_within_two_seconds, asked_rows, compacting_chat, filled, pressure, work_survives_compaction,
)
from tests.fakes.fake_llm_provider import Error, Text, ToolCall
from tests.waiting import async_wait_until

pytestmark = pytest.mark.usefixtures("authority_cwd_in_tmp")


def _answered_second(chat):
    """On its own, or in one turn with the first: quick messages of one chat may be joined."""
    return "re: and you" in chat.replies or any(
        "how are you\nand you" in text_of(row) for row in chat.rows() if row["role"] == "user")


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", CHATS)
async def test_a_message_during_turn_start_compression_is_answered_at_once(monkeypatch, tmp_path, platform):
    async with compacting_chat(monkeypatch, tmp_path, platform) as chat:
        summary = SlowSummary(chat)
        pressure(chat, "fill 3")
        await filled(chat)
        work_survives_compaction(chat, "alpha")
        chat.finish("alpha")
        await chat.say("work alpha")
        await summary.started(chat)
        try:
            await answered_within_two_seconds(chat)
        finally:
            summary.release.set()
        await chat.reply("report: alpha finished")
        await chat.quiet()
        assert chat.replies == ["re: how are you", "report: alpha finished"]
        asked = asked_rows(chat)
        assert [asked.count(text) for text in ("work alpha", "how are you")] == [1, 1]
        assert asked.index("work alpha") < asked.index("how are you")


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", CHATS)
async def test_a_message_during_mid_turn_compression_is_answered_at_once(monkeypatch, tmp_path, platform):
    async with compacting_chat(monkeypatch, tmp_path, platform) as chat:
        summary = SlowSummary(chat)
        await filled(chat)
        pressure(chat, "work alpha")
        work_survives_compaction(chat, "alpha")
        chat.finish("alpha")
        await chat.say("work alpha")
        await summary.started(chat)
        try:
            await answered_within_two_seconds(chat)
        finally:
            summary.release.set()
        await chat.reply("report: alpha finished")
        await chat.quiet()
        assert chat.replies == ["re: how are you", "report: alpha finished"]
        asked = asked_rows(chat)
        assert [asked.count(text) for text in ("work alpha", "how are you")] == [1, 1]


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", CHATS)
async def test_a_message_during_pre_turn_hygiene_is_answered_at_once(monkeypatch, tmp_path, platform):
    async with compacting_chat(monkeypatch, tmp_path, platform, hard_limit=8) as chat:
        summary = SlowSummary(chat)
        await filled(chat)
        work_survives_compaction(chat, "alpha")
        await chat.say("work alpha")
        await summary.started(chat)
        try:
            await answered_within_two_seconds(chat)
        finally:
            summary.release.set()
        chat.finish("alpha")
        await chat.reply("report: alpha finished")
        await chat.quiet()
        assert chat.replies == ["re: how are you", "report: alpha finished"]
        asked = asked_rows(chat)
        assert [asked.count(text) for text in ("work alpha", "how are you")] == [1, 1]


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", CHATS)
async def test_a_message_during_manual_compression_is_answered_at_once(monkeypatch, tmp_path, platform):
    async with compacting_chat(monkeypatch, tmp_path, platform) as chat:
        summary = SlowSummary(chat)
        await filled(chat)
        compressing = asyncio.ensure_future(chat.compress())
        await summary.started(chat)
        try:
            await answered_within_two_seconds(chat)
        finally:
            summary.release.set()
        await compressing
        if platform in MESSAGING:
            await chat.reply("Compressed:")
        await chat.quiet()
        kept = [1, 1, 1, 1] if platform is Platform.LOCAL else [0, 0, 0, 1]
        assert [asked_rows(chat).count(f"fill {index}") for index in range(4)] == kept
        assert asked_rows(chat).count("how are you") == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", CHATS)
async def test_two_quick_messages_during_compression_are_both_answered_at_once(monkeypatch, tmp_path, platform):
    async with compacting_chat(monkeypatch, tmp_path, platform) as chat:
        summary = SlowSummary(chat)
        await filled(chat)
        pressure(chat, "work alpha")
        work_survives_compaction(chat, "alpha")
        chat.finish("alpha")
        await chat.say("work alpha")
        await summary.started(chat)
        try:
            first = await chat.say("how are you")
            second = await chat.say("and you")
            assert await chat.reply("re: how are you", timeout=30) - first < 2
            await async_wait_until(lambda: _answered_second(chat), timeout=30, what="the second message's answer")
            assert time.monotonic() - second < 2
        finally:
            summary.release.set()
        await chat.reply("report: alpha finished")
        await chat.quiet()
        # The first one may answer as a report: the second made its turn leave the chat too.
        answers = [r.removeprefix("report: ") for r in chat.replies]
        assert [answers.count(r) for r in ("re: how are you", "alpha finished")] == [1, 1]
        said = "\n".join(text_of(r).split("[System: Earlier")[0] for r in chat.rows() if r["role"] == "user" and r["display_kind"] != "hidden")
        assert [said.splitlines().count(text) for text in ("work alpha", "how are you", "and you")] == [1, 1, 1]


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", CHATS)
async def test_stop_during_compression_ends_the_turn_and_keeps_history(monkeypatch, tmp_path, platform):
    async with compacting_chat(monkeypatch, tmp_path, platform) as chat:
        summary = SlowSummary(chat)
        await filled(chat)
        pressure(chat, "work alpha")
        work_survives_compaction(chat, "alpha")
        chat.finish("alpha")
        await chat.say("work alpha")
        await summary.started(chat)
        try:
            await chat.stop()
            await chat.idle()
        finally:
            summary.release.set()
        await chat.quiet()
        assert not any("finished" in reply for reply in chat.replies) and chat.moved() == []
        asked = asked_rows(chat)
        assert [asked.count(f"fill {index}") for index in range(4)] == [1, 1, 1, 1]
        assert asked.count("work alpha") == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", CHATS)
async def test_a_restart_during_compression_loses_and_repeats_nothing(monkeypatch, tmp_path, platform):
    async with compacting_chat(monkeypatch, tmp_path, platform) as chat:
        summary = SlowSummary(chat)
        await filled(chat)
        pressure(chat, "work alpha")
        work_survives_compaction(chat, "alpha")
        chat.finish("alpha")
        await chat.say("work alpha")
        await summary.started(chat)
        await answered_within_two_seconds(chat)
        stopping = chat.runner
        restarting = asyncio.ensure_future(chat.restart())
        await async_wait_until(lambda: not stopping._running, what="the gateway to stop")
        summary.release.set()
        await restarting
        await chat.quiet()
        asked = asked_rows(chat)
        assert [asked.count(f"fill {index}") for index in range(4)] == [1, 1, 1, 1]
        assert [asked.count(text) for text in ("work alpha", "how are you")] == [1, 1]


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", CHATS)
async def test_a_failed_summary_call_loses_nothing(monkeypatch, tmp_path, platform):
    async with compacting_chat(monkeypatch, tmp_path, platform) as chat:
        summary = SlowSummary(chat, fails=True)
        await filled(chat)
        pressure(chat, "work alpha")
        work_survives_compaction(chat, "alpha")
        chat.finish("alpha")
        await chat.say("work alpha")
        await summary.started(chat)
        try:
            await answered_within_two_seconds(chat)
        finally:
            summary.release.set()
        await chat.reply("report: ")
        await chat.quiet()
        asked = asked_rows(chat)
        assert [asked.count(f"fill {index}") for index in range(4)] == [1, 1, 1, 1]
        assert [asked.count(text) for text in ("work alpha", "how are you")] == [1, 1]


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", CHATS)
async def test_a_message_during_overflow_compression_is_answered_at_once(monkeypatch, tmp_path, platform):
    async with compacting_chat(monkeypatch, tmp_path, platform) as chat:
        summary = SlowSummary(chat)
        await filled(chat)
        refused = []

        def work(asked, since):
            if not refused:
                refused.append(True)
                return Error(400, "This model's maximum context length is 64000 tokens. "
                                  "However, your messages resulted in 70000 tokens.")
            if any(m["role"] == "tool" for m in since):
                return Text("alpha finished")
            return ToolCall("terminal", {"command": chat.command("alpha"), "timeout": 170})

        chat.script["work alpha"] = work
        chat.finish("alpha")
        await chat.say("work alpha")
        await summary.started(chat)
        try:
            await answered_within_two_seconds(chat)
        finally:
            summary.release.set()
        await chat.reply("report: alpha finished")
        await chat.quiet()
        assert chat.replies == ["re: how are you", "report: alpha finished"]


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", MESSAGING)
async def test_a_message_during_idle_compaction_is_answered_at_once(monkeypatch, tmp_path, platform):
    async with compacting_chat(monkeypatch, tmp_path, platform) as chat:
        summary = SlowSummary(chat)
        await filled(chat)
        key = next(iter(chat.runner._agent_cache))
        compacting = asyncio.ensure_future(chat.runner._compact_before_cache_expiry(
            key, chat.runner._cached_agent_for(key), asyncio.Semaphore(1)))
        await summary.started(chat)
        try:
            await answered_within_two_seconds(chat)
        finally:
            summary.release.set()
        await compacting
        await chat.quiet()
        assert asked_rows(chat).count("how are you") == 1
