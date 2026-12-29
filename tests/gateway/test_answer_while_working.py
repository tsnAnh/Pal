"""A person's message is answered at once while an earlier turn of the chat still works in the background."""

import pytest

from agent.turn_move import MoveRefused
from tests.fakes.busy_chat import CHATS, MESSAGING, busy_chat, first_line, job_id
from tests.fakes.fake_llm_provider import Text, ToolCall
from tests.waiting import async_wait_until


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", CHATS)
async def test_a_message_during_a_long_command_is_answered_at_once_and_the_work_reports_once(
        monkeypatch, tmp_path, platform):
    async with busy_chat(monkeypatch, tmp_path, platform) as chat:
        await chat.say("work alpha")
        await chat.working("alpha")
        asked = await chat.say("how are you")
        assert await chat.reply("re: how are you") - asked < 2
        chat.finish("alpha")
        await chat.reply("report: alpha finished")
        await chat.quiet()
        assert chat.replies == ["re: how are you", "report: alpha finished"]


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", CHATS)
async def test_two_jobs_run_beside_the_chat_and_each_reports_on_its_own(monkeypatch, tmp_path, platform):
    async with busy_chat(monkeypatch, tmp_path, platform) as chat:
        notes = []
        chat.script["status"] = lambda asked, since: notes.append(asked) or Text("two are running")
        await chat.say("work alpha")
        await chat.working("alpha")
        await chat.say("work beta")
        await chat.working("beta")
        asked = await chat.say("status")
        assert await chat.reply("two are running") - asked < 2
        assert job_id(notes[0], "alpha") != job_id(notes[0], "beta")
        chat.finish("alpha"), chat.finish("beta")
        await chat.reply("report: alpha finished")
        await chat.reply("report: beta finished")
        await chat.quiet()
        assert sorted(chat.replies) == ["report: alpha finished", "report: beta finished", "two are running"]


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", CHATS)
async def test_each_turn_is_stored_once_in_its_own_session(monkeypatch, tmp_path, platform):
    async with busy_chat(monkeypatch, tmp_path, platform) as chat:
        await chat.say("hello")
        await chat.reply("re: hello")
        await chat.say("work alpha")
        await chat.working("alpha")
        await chat.say("how are you")
        await chat.reply("re: how are you")
        [job] = chat.moved()
        chat.finish("alpha")
        await chat.reply("report: alpha finished")
        await chat.idle()
        shown = [(r["role"], first_line(r)) for r in chat.rows() if r["display_kind"] != "hidden" and first_line(r)]
        assert shown == [("user", "hello"), ("assistant", "re: hello"), ("user", "work alpha"),
                         ("user", "how are you"), ("assistant", "re: how are you"),
                         ("user", shown[5][1]), ("assistant", "report: alpha finished")]
        work = [(r["role"], first_line(r)) for r in chat.rows(job["agent"].session_id)]
        assert work[:3] == [("user", "hello"), ("assistant", "re: hello"), ("user", "work alpha")]
        assert [role for role, _ in work[3:]] == ["assistant", "tool", "assistant"]
        assert "alpha-output" in work[4][1] and work[5][1] == "alpha finished"


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", CHATS)
async def test_an_answer_being_written_is_finished_first(monkeypatch, tmp_path, platform):
    async with busy_chat(monkeypatch, tmp_path, platform) as chat:
        writing = "word " * 40 + "end of story"
        chat.script["tell me a story"] = lambda asked, since: Text(writing, delay_per_chunk=0.05)
        await chat.say("tell me a story")
        await async_wait_until(chat.writing, timeout=60, what="the story to begin")
        await chat.say("how are you")
        await chat.reply("re: how are you")
        assert chat.replies == [writing, "re: how are you"] and chat.moved() == []


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", MESSAGING)
async def test_work_that_cannot_leave_keeps_the_message_and_says_why_in_the_log(
        monkeypatch, tmp_path, platform, caplog):
    async with busy_chat(monkeypatch, tmp_path, platform) as chat:
        monkeypatch.setattr("gateway.turn_move.blocks_move", lambda agent: MoveRefused("a made-up reason"))
        caplog.set_level("INFO", logger="gateway.session_absorb")
        monkeypatch.setattr(chat.runner, "_busy_input_mode", "queue")
        await chat.say("work alpha")
        await chat.working("alpha")
        await chat.say("how are you")
        await async_wait_until(chat.waiting, what="the message to queue")
        assert "re: how are you" not in chat.replies
        chat.finish("alpha")
        await chat.reply("re: how are you")
        assert [r for r in chat.replies if "re:" in r or "finished" in r] == ["alpha finished", "re: how are you"]
        assert "a made-up reason" in caplog.text


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", CHATS)
async def test_work_no_person_started_gives_way_too(monkeypatch, tmp_path, platform):
    async with busy_chat(monkeypatch, tmp_path, platform) as chat:
        chat.script["ASYNC DELEGATION COMPLETE"] = lambda asked, since: (
            Text("report: checked") if "report: checked" in asked or any(m["role"] == "tool" for m in since)
            else ToolCall("terminal", {"command": chat.command("check"), "timeout": 170}))
        await chat.say("work alpha")
        await chat.working("alpha")
        await chat.say("hello")
        await chat.reply("re: hello")
        chat.finish("alpha")
        await chat.working("check")
        asked = await chat.say("how are you")
        assert await chat.reply("re: how are you") - asked < 2
        chat.finish("check")
        await chat.reply("report: checked")


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", CHATS)
async def test_a_message_sent_right_after_another_is_answered_at_once(monkeypatch, tmp_path, platform):
    async with busy_chat(monkeypatch, tmp_path, platform) as chat:
        await chat.say("work alpha")
        await async_wait_until(lambda: chat.authority.executing, interval=0.001, what="the first message's turn to begin")
        await chat.say("how are you")
        await chat.reply("re: how are you")
        assert len(chat.moved()) == 1
        chat.finish("alpha")
        await chat.reply("report: alpha finished")


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", MESSAGING)
async def test_another_bots_message_moves_nothing(monkeypatch, tmp_path, platform):
    async with busy_chat(monkeypatch, tmp_path, platform) as chat:
        monkeypatch.setattr(chat.runner, "_busy_input_mode", "queue")
        await chat.say("work alpha")
        await chat.working("alpha")
        await chat.say("beep", is_bot=True)
        await async_wait_until(chat.waiting, what="the other bot's message to queue")
        assert chat.moved() == [] and not [r for r in chat.replies if "beep" in r]
