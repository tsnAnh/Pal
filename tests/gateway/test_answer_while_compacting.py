"""A person's message is answered at once while the chat's context is being compressed."""

import asyncio
import threading
import time

import pytest

from tests.fakes.busy_chat import CHATS, MESSAGING, busy_chat, first_line, text_of
from tests.fakes.fake_llm_provider import Error, Text, ToolCall
from tests.waiting import async_wait_until

pytestmark = pytest.mark.usefixtures("authority_cwd_in_tmp")

_COMPRESSION = """compression:
  threshold_tokens: 30000
  protect_first_n: 0
  protect_last_n: 2
  prepare_ahead: false
  hygiene_hard_message_limit: {hard_limit}
"""
_BIG = " ".join(f"detail-{n}" for n in range(3000))
_SUMMARY_MARK = "summarization agent"


class SlowSummary:
    """The fake summary call: it answers only when released, or fails when told to."""

    def __init__(self, chat, *, fails=False, held_calls=None):
        self.release, self.asked, self.fails = threading.Event(), [], fails
        self.held_calls = held_calls
        chat.model.set_aux_responder(self)

    def __call__(self, record):
        wire = str(record["body"]["messages"])
        if _SUMMARY_MARK not in wire:
            return Text("title")
        self.asked.append(wire)
        if self.held_calls is None or len(self.asked) <= self.held_calls:
            self.release.wait(60)
        return Error(500) if self.fails else Text("## Active Task\nSUMMARY OF EARLIER TURNS")

    async def started(self, chat):
        await async_wait_until(lambda: self.asked, timeout=60, what="the summary call to start")


async def _filled(chat, turns=4):
    for index in range(turns):
        chat.script[f"fill {index}"] = lambda asked, since: Text(_BIG, chunk_chars=4000)
        await chat.say(f"fill {index}")
        await async_wait_until(lambda: sum(_BIG.strip() in r for r in chat.replies) == index + 1, timeout=60,
                               what=f"fill {index} to be answered")
        await chat.idle()
    chat.script.clear()
    chat.adapter.sent.clear()
    getattr(chat, "frames", []).clear()


def _pressure(chat, marker):
    """Report a full window for the request answering *marker*, and for the turns after it until compacted."""
    def tokens(body):
        wire = str(body["messages"])
        return 100_000 if marker in wire and "SUMMARY OF EARLIER TURNS" not in wire else 100
    chat.model.prompt_tokens_fn = tokens


def _chat(monkeypatch, tmp_path, platform, *, hard_limit=5000):
    return busy_chat(monkeypatch, tmp_path, platform, extra_config=_COMPRESSION.format(hard_limit=hard_limit))


def _work_survives_compaction(chat, name):
    """A compacted turn's newest user row carries the summary too, so the request is matched anywhere in it."""
    chat.script[f"work {name}"] = lambda asked, since: (
        Text(f"{name} finished") if any(m["role"] == "tool" for m in since)
        else ToolCall("terminal", {"command": chat.command(name), "timeout": 170}))


def _answered_second(chat):
    """On its own, or in one turn with the first: quick messages of one chat may be joined."""
    return "re: and you" in chat.replies or any(
        "how are you\nand you" in text_of(row) for row in chat.rows() if row["role"] == "user")


def _asked_rows(chat, session_id=None):
    return [first_line(r) for r in chat.rows(session_id)
            if r["role"] == "user" and r["display_kind"] != "hidden" and not first_line(r).startswith("[")]


async def _answered_within_two_seconds(chat, text="how are you"):
    asked = await chat.say(text)
    waited = await chat.reply(f"re: {text}", timeout=30) - asked
    print(f"WAITED {waited:.2f}s for {text!r}")
    assert waited < 2


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", CHATS)
async def test_a_message_during_turn_start_compression_is_answered_at_once(monkeypatch, tmp_path, platform):
    async with _chat(monkeypatch, tmp_path, platform) as chat:
        summary = SlowSummary(chat)
        _pressure(chat, "fill 3")
        await _filled(chat)
        _work_survives_compaction(chat, "alpha")
        chat.finish("alpha")
        await chat.say("work alpha")
        await summary.started(chat)
        try:
            await _answered_within_two_seconds(chat)
        finally:
            summary.release.set()
        await chat.reply("report: alpha finished")
        await chat.quiet()
        assert chat.replies == ["re: how are you", "report: alpha finished"]
        asked = _asked_rows(chat)
        assert [asked.count(text) for text in ("work alpha", "how are you")] == [1, 1]
        assert asked.index("work alpha") < asked.index("how are you")


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", CHATS)
async def test_a_message_during_mid_turn_compression_is_answered_at_once(monkeypatch, tmp_path, platform):
    async with _chat(monkeypatch, tmp_path, platform) as chat:
        summary = SlowSummary(chat)
        await _filled(chat)
        _pressure(chat, "work alpha")
        _work_survives_compaction(chat, "alpha")
        chat.finish("alpha")
        await chat.say("work alpha")
        await summary.started(chat)
        try:
            await _answered_within_two_seconds(chat)
        finally:
            summary.release.set()
        await chat.reply("report: alpha finished")
        await chat.quiet()
        assert chat.replies == ["re: how are you", "report: alpha finished"]
        asked = _asked_rows(chat)
        assert [asked.count(text) for text in ("work alpha", "how are you")] == [1, 1]


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", CHATS)
async def test_a_message_during_pre_turn_hygiene_is_answered_at_once(monkeypatch, tmp_path, platform):
    async with _chat(monkeypatch, tmp_path, platform, hard_limit=8) as chat:
        summary = SlowSummary(chat)
        await _filled(chat)
        _work_survives_compaction(chat, "alpha")
        await chat.say("work alpha")
        await summary.started(chat)
        try:
            await _answered_within_two_seconds(chat)
        finally:
            summary.release.set()
        chat.finish("alpha")
        await chat.reply("report: alpha finished")
        await chat.quiet()
        assert chat.replies == ["re: how are you", "report: alpha finished"]
        asked = _asked_rows(chat)
        assert [asked.count(text) for text in ("work alpha", "how are you")] == [1, 1]


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", CHATS)
async def test_a_message_during_manual_compression_is_answered_at_once(monkeypatch, tmp_path, platform):
    async with _chat(monkeypatch, tmp_path, platform) as chat:
        summary = SlowSummary(chat)
        await _filled(chat)
        compressing = asyncio.ensure_future(chat.compress())
        await summary.started(chat)
        try:
            await _answered_within_two_seconds(chat)
        finally:
            summary.release.set()
        await compressing
        await chat.quiet()
        assert [_asked_rows(chat).count(f"fill {index}") for index in range(4)] in ([1, 1, 1, 1], [0, 0, 0, 0])
        assert _asked_rows(chat).count("how are you") == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", CHATS)
async def test_two_quick_messages_during_compression_are_both_answered_at_once(monkeypatch, tmp_path, platform):
    async with _chat(monkeypatch, tmp_path, platform) as chat:
        summary = SlowSummary(chat)
        await _filled(chat)
        _pressure(chat, "work alpha")
        _work_survives_compaction(chat, "alpha")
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
    async with _chat(monkeypatch, tmp_path, platform) as chat:
        summary = SlowSummary(chat)
        await _filled(chat)
        _pressure(chat, "work alpha")
        _work_survives_compaction(chat, "alpha")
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
        asked = _asked_rows(chat)
        assert [asked.count(f"fill {index}") for index in range(4)] == [1, 1, 1, 1]
        assert asked.count("work alpha") == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", CHATS)
async def test_a_restart_during_compression_loses_and_repeats_nothing(monkeypatch, tmp_path, platform):
    async with _chat(monkeypatch, tmp_path, platform) as chat:
        summary = SlowSummary(chat)
        await _filled(chat)
        _pressure(chat, "work alpha")
        _work_survives_compaction(chat, "alpha")
        chat.finish("alpha")
        await chat.say("work alpha")
        await summary.started(chat)
        await _answered_within_two_seconds(chat)
        stopping = chat.runner
        restarting = asyncio.ensure_future(chat.restart())
        await async_wait_until(lambda: not stopping._running, what="the gateway to stop")
        summary.release.set()
        await restarting
        await chat.quiet()
        asked = _asked_rows(chat)
        assert [asked.count(f"fill {index}") for index in range(4)] == [1, 1, 1, 1]
        assert [asked.count(text) for text in ("work alpha", "how are you")] == [1, 1]


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", CHATS)
async def test_a_failed_summary_call_loses_nothing(monkeypatch, tmp_path, platform):
    async with _chat(monkeypatch, tmp_path, platform) as chat:
        summary = SlowSummary(chat, fails=True)
        await _filled(chat)
        _pressure(chat, "work alpha")
        _work_survives_compaction(chat, "alpha")
        chat.finish("alpha")
        await chat.say("work alpha")
        await summary.started(chat)
        try:
            await _answered_within_two_seconds(chat)
        finally:
            summary.release.set()
        await chat.reply("report: ")
        await chat.quiet()
        asked = _asked_rows(chat)
        assert [asked.count(f"fill {index}") for index in range(4)] == [1, 1, 1, 1]
        assert [asked.count(text) for text in ("work alpha", "how are you")] == [1, 1]


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", CHATS)
async def test_a_message_during_overflow_compression_is_answered_at_once(monkeypatch, tmp_path, platform):
    async with _chat(monkeypatch, tmp_path, platform) as chat:
        summary = SlowSummary(chat)
        await _filled(chat)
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
            await _answered_within_two_seconds(chat)
        finally:
            summary.release.set()
        await chat.reply("report: alpha finished")
        await chat.quiet()
        assert chat.replies == ["re: how are you", "report: alpha finished"]


def _overflows_once(then):
    refused = []

    def respond(asked, since):
        if not refused:
            refused.append(True)
            return Error(400, "This model's maximum context length is 64000 tokens. "
                              "However, your messages resulted in 70000 tokens.")
        return then(asked, since)
    return respond


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", CHATS)
async def test_tool_rounds_beside_a_held_summary_leave_overflow_recovery_its_attempts(monkeypatch, tmp_path, platform):
    async with _chat(monkeypatch, tmp_path, platform) as chat:
        summary = SlowSummary(chat, held_calls=2)
        await _filled(chat)
        _work_survives_compaction(chat, "alpha")
        chat.script["work alpha"] = _overflows_once(chat.script["work alpha"])
        rounds, overflowed = [], []
        refuse = _overflows_once(lambda asked, since: Text("beta finished"))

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
    async with _chat(monkeypatch, tmp_path, platform) as chat:
        summary = SlowSummary(chat, held_calls=1)
        await _filled(chat)
        _work_survives_compaction(chat, "alpha")
        chat.script["work alpha"] = _overflows_once(chat.script["work alpha"])
        await chat.say("work alpha")
        await summary.started(chat)
        _pressure(chat, "how are you")
        try:
            await _answered_within_two_seconds(chat)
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


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", MESSAGING)
async def test_a_message_during_idle_compaction_is_answered_at_once(monkeypatch, tmp_path, platform):
    async with _chat(monkeypatch, tmp_path, platform) as chat:
        summary = SlowSummary(chat)
        await _filled(chat)
        key = next(iter(chat.runner._agent_cache))
        compacting = asyncio.ensure_future(chat.runner._compact_before_cache_expiry(
            key, chat.runner._cached_agent_for(key), asyncio.Semaphore(1)))
        await summary.started(chat)
        try:
            await _answered_within_two_seconds(chat)
        finally:
            summary.release.set()
        await compacting
        await chat.quiet()
        assert _asked_rows(chat).count("how are you") == 1
