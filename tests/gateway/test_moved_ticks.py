"""A /loop or heartbeat tick that left its chat for a person's message settles when its job ends."""

import time

import pytest

from gateway.config import Platform
from hermes_cli import goals
from hermes_cli.heartbeat import HeartbeatManager, save_heartbeat
from hermes_cli.loops import LoopManager, dispatch_loop_command, list_active_loops
from tests.fakes.busy_chat import CHATS, busy_chat
from tests.fakes.fake_llm_provider import Text, ToolCall
from tests.waiting import async_wait_until

FINISHED = "✓ Loop finished after 1 tick — task complete."


def ticks_answer(chat, answer):
    def work(asked, since):
        if any(m["role"] == "tool" for m in since):
            return Text(answer)
        return ToolCall("terminal", {"command": chat.command("alpha"), "timeout": 170})
    chat.script["work alpha"] = work


async def scan(chat, later=0):
    for sid, state in list_active_loops():
        await chat.runner._loop_wakeup_fire_one(sid, state, time.time() + later, set())


async def start_loop(chat, command, answer):
    ticks_answer(chat, answer)
    await chat.say("hello")
    await chat.reply("re: hello")
    await chat.idle()
    dispatch_loop_command(LoopManager(chat.session_id()), command)
    await scan(chat)
    await chat.working("alpha")


async def interrupt(chat):
    await chat.say("how are you")
    await chat.reply("re: how are you")
    await chat.idle()
    assert len(chat.moved()) == 1


async def settled(chat):
    """Every report of finished work is out: it was in line by the first answer, so before the second."""
    await chat.quiet()
    for text in ("bye", "bye again"):
        await chat.say(text)
        await chat.reply(f"re: {text}")
        await chat.idle()


def loop(chat):
    return LoopManager(chat.session_id()).state


def shown(chat):
    """What the chat shows after the person's answer, a finished loop's notice included."""
    if chat.platform is not Platform.LOCAL:
        texts = chat.replies
    else:
        texts = [f["params"]["payload"]["text"] for f in chat.frames
                 if f["params"]["type"] == "message.complete" and f["params"]["payload"].get("text")
                 or f["params"]["type"] == "status.update" and f["params"]["payload"].get("kind") == "goal"]
    return [text for text in texts[texts.index("re: how are you") + 1:] if not text.startswith("re: bye")]


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", CHATS)
async def test_a_moved_tick_keeps_its_claim_and_its_jobs_reply_ends_the_loop(monkeypatch, tmp_path, platform):
    async with busy_chat(monkeypatch, tmp_path, platform) as chat:
        await start_loop(chat, "1h work alpha", "alpha finished\nLOOP_COMPLETE")
        claim = loop(chat).queued_turn
        await interrupt(chat)
        await scan(chat, later=7200)
        assert LoopManager(chat.session_id()).owns_tick(claim) and loop(chat).ticks_fired == 1
        chat.finish("alpha")
        await async_wait_until(lambda: FINISHED in shown(chat), timeout=30, what="the loop's notice")
        assert loop(chat).status == "done" and shown(chat) == ["report: alpha finished", FINISHED]


@pytest.mark.asyncio
async def test_a_moved_ticks_stop_condition_is_judged_on_its_jobs_reply(monkeypatch, tmp_path):
    judged = []
    monkeypatch.setattr(goals, "judge_goal", lambda until, reply: judged.append((until, reply)) or (
        "done", "alpha is green", False, None, False))
    async with busy_chat(monkeypatch, tmp_path, Platform.SLACK) as chat:
        await start_loop(chat, "1h work alpha --until alpha is green", "alpha finished")
        await interrupt(chat)
        assert judged == []
        chat.finish("alpha")
        await chat.reply("Loop finished")
        assert judged == [("alpha is green", "alpha finished")] and loop(chat).status == "done"


@pytest.mark.asyncio
async def test_a_stopped_job_releases_its_tick(monkeypatch, tmp_path):
    async with busy_chat(monkeypatch, tmp_path, Platform.SLACK) as chat:
        await start_loop(chat, "1h work alpha", "alpha finished\nLOOP_COMPLETE")
        await interrupt(chat)
        assert loop(chat).awaiting_response
        [job] = chat.moved()
        chat.script["stop it"] = lambda asked, since: (
            Text("told") if any(m["role"] == "tool" for m in since)
            else ToolCall("delegate_task", {"action": "stop", "subagent_id": job["subagent_id"]}))
        await chat.say("stop it")
        await chat.reply("told")
        await chat.quiet()
        assert loop(chat).status == "active" and not loop(chat).awaiting_response
        assert not [text for text in chat.replies if "Loop finished" in text]


@pytest.mark.asyncio
async def test_a_failed_job_releases_its_tick(monkeypatch, tmp_path):
    async with busy_chat(monkeypatch, tmp_path, Platform.SLACK) as chat:
        await start_loop(chat, "1h work alpha", "alpha finished\nLOOP_COMPLETE")
        await interrupt(chat)
        assert loop(chat).awaiting_response
        [job] = chat.moved()

        def crash(*_args, **_kwargs):
            raise RuntimeError("a made-up crash")
        monkeypatch.setattr(job["agent"], "_interruptible_streaming_api_call", crash)
        monkeypatch.setattr(job["agent"], "_interruptible_api_call", crash)
        monkeypatch.setattr(job["agent"], "_api_max_retries", 1)
        chat.finish("alpha")
        await chat.reply("report: The subagent did not complete successfully (status=failed).")
        assert loop(chat).status == "active" and not loop(chat).awaiting_response


@pytest.mark.asyncio
async def test_a_job_cut_by_a_gateway_restart_releases_its_tick(monkeypatch, tmp_path):
    async with busy_chat(monkeypatch, tmp_path, Platform.SLACK) as chat:
        await start_loop(chat, "1h work alpha", "alpha finished\nLOOP_COMPLETE")
        await interrupt(chat)
        assert loop(chat).awaiting_response
        sid = chat.session_id()
        await chat.restart()
        await scan(chat, later=60)
        state = LoopManager(sid).state
        assert state.status == "active" and not state.awaiting_response


def start_heartbeat(chat):
    manager = HeartbeatManager(chat.session_id())
    manager.set("work alpha", 600)
    manager.state.last_fired_at = manager.state.created_at = time.time() - 700
    save_heartbeat(chat.session_id(), manager.state)


async def beat(chat):
    key = chat.runner.session_store.lookup_by_session_id(chat.session_id()).session_key
    source = chat.authority.sessions[chat.session_id()].source
    await chat.runner._heartbeat_poll_once({key: (source, chat.session_id())})


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", CHATS)
@pytest.mark.parametrize("answer, reported", [("[SILENT]", []), ("the disk is full", ["report: the disk is full"])])
async def test_a_moved_heartbeat_says_what_it_would_have_said_in_the_chat(
        monkeypatch, tmp_path, platform, answer, reported):
    async with busy_chat(monkeypatch, tmp_path, platform) as chat:
        ticks_answer(chat, answer)
        await chat.say("hello")
        await chat.reply("re: hello")
        await chat.idle()
        start_heartbeat(chat)
        await beat(chat)
        await chat.working("alpha")
        await interrupt(chat)
        start_heartbeat(chat)
        fired = HeartbeatManager(chat.session_id()).state.fire_count
        await beat(chat)
        assert HeartbeatManager(chat.session_id()).state.fire_count == fired
        chat.finish("alpha")
        await settled(chat)
        assert shown(chat) == reported


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", CHATS)
async def test_a_quiet_loop_tick_that_found_nothing_only_ends_its_tick(monkeypatch, tmp_path, platform):
    async with busy_chat(monkeypatch, tmp_path, platform) as chat:
        await start_loop(chat, "1h work alpha --times 1", "[SILENT]")
        await interrupt(chat)
        chat.finish("alpha")
        await settled(chat)
        assert loop(chat).status == "done" and shown(chat) == ["✓ Loop finished — ran 1/1 times."]
