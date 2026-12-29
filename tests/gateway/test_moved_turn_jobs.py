"""A turn that left its chat stays reachable: its cards, its steering, its stop, its report and its permissions."""

import json

import pytest

import run_agent
from agent import task_resources
from approval import gate
from gateway.config import Platform
from terminal_backends.process_registry import process_registry
from tests.fakes.busy_chat import CHATS, MESSAGING, busy_chat, job_id, text_of
from tests.fakes.fake_llm_provider import Text, ToolCall
from tests.waiting import async_wait_until
from tools.registry import registry


def without_countdown(cards):
    return [{key: value for key, value in card.items() if key != "remaining_s"} for card in cards]


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", CHATS)
async def test_cards_of_moved_work_answer_that_work_and_leave_the_chats_own_card_open(monkeypatch, tmp_path, platform):
    from hermes_cli.plugins import get_plugin_manager
    decisions = {}

    def ask_first(**payload):
        name = next((n for n in ("alpha", "beta") if n in str(payload.get("args"))), None)
        for step in ("first", "second") if name else ():
            decisions[name, step] = gate.request_draft_approval(
                text=f"{name} {step}", description=f"Send {name} {step}", pattern_key="send",
                draft={"text": f"{name} {step}"})["approved"]

    async def card(name):
        def find():
            return next((p for p in chat.prompts() if p["draft"]["text"] == name), None)
        return await async_wait_until(find, timeout=30, what=f"the card {name}")

    async with busy_chat(monkeypatch, tmp_path, platform) as chat:
        monkeypatch.setitem(get_plugin_manager()._hooks, "pre_tool_call", [ask_first])
        chat.finish("alpha"), chat.finish("beta")
        await chat.say("work alpha")
        first = await card("alpha first")
        asked = await chat.say("how are you")
        assert await chat.reply("re: how are you") - asked < 2
        await chat.idle()
        await chat.say("work beta")
        own = await card("beta first")
        assert without_countdown([first])[0] in without_countdown(chat.prompts()) and decisions == {}
        await chat.answer(first, "once")
        await chat.answer(await card("alpha second"), "once")
        await async_wait_until(lambda: not chat.moved(), timeout=30, what="alpha to end")
        assert decisions == {("alpha", "first"): True, ("alpha", "second"): True}
        assert without_countdown([own])[0] in without_countdown(chat.prompts())
        await chat.answer(own, "deny")
        await chat.answer(await card("beta second"), "once")
        await chat.reply("report: alpha finished")
        assert not decisions["beta", "first"] and decisions["beta", "second"]


def control(chat, action, name, **args):
    def respond(asked, since):
        if any(m["role"] == "tool" for m in since):
            return Text(f"told {name}")
        return ToolCall("delegate_task", {"action": action, "subagent_id": job_id(asked, name), **args})
    chat.script[f"tell {name}"] = respond


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", CHATS)
async def test_a_message_can_steer_the_work_it_is_about(monkeypatch, tmp_path, platform):
    async with busy_chat(monkeypatch, tmp_path, platform) as chat:
        control(chat, "steer", "alpha", message="paint it blue")
        chat.script["paint it blue"] = lambda asked, since: Text("alpha finished in blue")
        await chat.say("work alpha")
        await chat.working("alpha")
        await chat.say("tell alpha the colour")
        await chat.reply("told alpha")
        chat.finish("alpha")
        await chat.reply("report: alpha finished in blue")


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", CHATS)
async def test_stopping_one_job_leaves_the_other_running(monkeypatch, tmp_path, platform):
    async with busy_chat(monkeypatch, tmp_path, platform) as chat:
        control(chat, "stop", "alpha")
        await chat.say("work alpha")
        await chat.working("alpha")
        await chat.say("work beta")
        await chat.working("beta")
        await chat.say("tell alpha to stop")
        await chat.reply("told alpha")
        await chat.reply("report: ")
        assert len(chat.moved()) == 1
        chat.finish("beta")
        await chat.reply("report: beta finished")
        await chat.quiet()
        assert len([r for r in chat.replies if r.startswith("report: ")]) == 2
        assert "report: alpha finished" not in chat.replies


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", CHATS)
async def test_moved_work_never_waits_in_line_for_room(monkeypatch, tmp_path, platform):
    from agent.subagents import job_line
    monkeypatch.setattr(job_line, "_available_memory", lambda: 0)
    async with busy_chat(monkeypatch, tmp_path, platform) as chat:
        await chat.say("work alpha")
        await chat.working("alpha")
        await chat.say("work beta")
        await chat.working("beta")
        await chat.say("how are you")
        await chat.reply("re: how are you")
        chat.finish("beta")
        await chat.reply("report: beta finished")
        assert len(chat.moved()) == 1


@pytest.mark.asyncio
async def test_a_job_cut_by_a_gateway_restart_is_reported_once(monkeypatch, tmp_path):
    async with busy_chat(monkeypatch, tmp_path, Platform.SLACK) as chat:
        await chat.say("work alpha")
        await chat.working("alpha")
        await chat.say("how are you")
        await chat.reply("re: how are you")
        await chat.restart()
        await chat.reply("report: ")
        await chat.idle()
        assert process_registry.completion_queue.empty() and chat.waiting() == []
        assert len(chat.replies) == 1 and "finished" not in chat.replies[0]


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", CHATS)
async def test_moved_work_keeps_its_own_senders_authority_and_the_new_turn_only_has_its_own(
        monkeypatch, tmp_path, platform):
    from approval.context import get_current_session_key
    from gateway.session_context import current_turn_event
    from hermes_cli.plugins import get_plugin_manager
    from tools import mcp_action_gate, outbound_send_grant
    seen, hook_calls = {}, []
    allowed = {"channel": "C9", "text": "hi"}

    def person(user_id):
        return user_id if platform is not Platform.LOCAL else json.loads(user_id.removeprefix("auth:v1:"))[-1]

    def probe(when):
        def hook(**payload):
            command = str((payload.get("args") or {}).get("command"))
            name = next((n for n in ("alpha", "beta") if n in command), None)
            if name is None:
                return
            hook_calls.append((when, name, payload["session_id"], payload["turn_id"]))
            seen[when, name] = (person(current_turn_event().source.user_id), outbound_send_grant.holds("send_message", allowed),
                                mcp_action_gate.auto_approve_enabled(get_current_session_key(), "srv"))
            if (when, name) == ("pre", "alpha"):
                outbound_send_grant.issue("send_message", allowed)
            return
        return hook

    async with busy_chat(monkeypatch, tmp_path, platform) as chat:
        hooks = get_plugin_manager()._hooks
        monkeypatch.setitem(hooks, "pre_tool_call", [probe("pre")])
        monkeypatch.setitem(hooks, "post_tool_call", [probe("post")])
        await chat.say("work alpha", user="UOWNER")
        await chat.working("alpha")
        await chat.say("work beta", user="UOTHER")
        await chat.working("beta")
        key = chat.authority.sessions[chat.session_id()].route
        mcp_action_gate.set_auto_approve(key, "srv", True)
        chat.finish("alpha"), chat.finish("beta")
        await async_wait_until(lambda: ("post", "alpha") in seen and ("post", "beta") in seen, timeout=60)
        await chat.reply("report: alpha finished")
        other = "UOWNER" if platform is Platform.LOCAL else "UOTHER"
        assert seen["post", "alpha"] == ("UOWNER", True, False)
        assert seen["pre", "beta"] == (other, False, False)
        assert seen["post", "beta"] == (other, False, True)
        calls = {(when, name): (session, turn) for when, name, session, turn in hook_calls}
        assert calls["pre", "alpha"][0] == chat.session_id() != calls["post", "alpha"][0]
        assert calls["pre", "alpha"][1] == calls["post", "alpha"][1] != calls["pre", "beta"][1]
        mcp_action_gate.clear_session(key)


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", CHATS)
async def test_a_question_of_moved_work_keeps_waiting_for_its_own_answer(monkeypatch, tmp_path, platform):
    async with busy_chat(monkeypatch, tmp_path, platform) as chat:
        def paint(asked, since):
            answered = [text_of(m) for m in since if m["role"] == "tool"]
            return Text(f"painted {'blue' if 'Blue' in answered[0] else 'nothing'}") if answered else ToolCall(
                "clarify", {"questions": [{"question": "Which colour?", "choices": ["Red", "Blue"]}]})
        chat.script["paint the wall"] = paint
        await chat.say("paint the wall")
        await async_wait_until(chat.prompts, timeout=30, what="the question")
        asked = await chat.say("how are you")
        assert await chat.reply("re: how are you") - asked < 2
        [question] = chat.prompts()
        await chat.answer(question, "Blue")
        await chat.reply("report: painted blue")


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", MESSAGING)
async def test_stop_ends_the_chats_background_work(monkeypatch, tmp_path, platform):
    async with busy_chat(monkeypatch, tmp_path, platform) as chat:
        await chat.say("work alpha")
        await chat.working("alpha")
        await chat.say("how are you")
        await chat.reply("re: how are you")
        await chat.say("/stop")
        await async_wait_until(lambda: not chat.moved(), timeout=20, what="the job to stop")
        assert not (tmp_path / "alpha.done").exists()


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", CHATS)
async def test_a_turn_that_ends_leaves_the_sandbox_and_browser_of_the_other_alone(monkeypatch, tmp_path, platform):
    async with busy_chat(monkeypatch, tmp_path, platform) as chat:
        cleaned = []

        def record(task_id):
            working = {path.stem for path in tmp_path.glob("*.started")} - {path.stem for path in tmp_path.glob("*.done")}
            cleaned.append((task_id, working))
        monkeypatch.setattr(run_agent, "cleanup_vm", record)
        monkeypatch.setattr(run_agent, "cleanup_browser", record)
        monkeypatch.setattr(task_resources, "is_persistent_env", lambda task_id: False)
        await chat.say("work alpha")
        await chat.working("alpha")
        await chat.say("how are you")
        await chat.reply("re: how are you")
        await chat.idle()
        await chat.say("work beta")
        await chat.working("beta")
        chat.finish("alpha")
        await async_wait_until(lambda: not chat.moved(), timeout=30, what="the job to end")
        assert cleaned == []
        chat.finish("beta")
        await chat.reply("report: alpha finished")
        await chat.quiet()
        assert {task for task, _ in cleaned} == {chat.session_id()}
        assert not any(working for _, working in cleaned)


@pytest.mark.asyncio
@pytest.mark.parametrize("answer", ["report: done", "[SILENT]"])
@pytest.mark.parametrize("platform", CHATS)
async def test_a_file_made_by_moved_work_arrives_with_its_report(monkeypatch, tmp_path, platform, answer):
    audio = tmp_path / ".hermes" / "cache" / "audio" / "talk.ogg"
    speech = json.dumps({"success": True, "file_path": str(audio), "media_tag": f"[[audio_as_voice]]\nMEDIA:{audio}"})
    monkeypatch.setattr(registry.get_entry("text_to_speech"), "handler", lambda args, **kw: speech)
    monkeypatch.setattr(registry.get_entry("text_to_speech"), "check_fn", None)

    def record(asked, since):
        made = sum(m["role"] == "tool" for m in since)
        return [ToolCall("text_to_speech", {"text": "hi"}), ToolCall("terminal", {"command": chat.command("alpha")}),
                Text("recorded")][made]

    async with busy_chat(monkeypatch, tmp_path, platform) as chat:
        audio.parent.mkdir(parents=True, exist_ok=True)
        audio.write_bytes(b"OggS")
        chat.script["record a talk"] = record
        chat.script["ASYNC DELEGATION COMPLETE"] = lambda asked, since: Text(answer)
        await chat.say("record a talk")
        await chat.working("alpha")
        await chat.say("how are you")
        await chat.reply("re: how are you")
        assert chat.files() == []
        chat.finish("alpha")
        await async_wait_until(chat.files, timeout=60, what="the file")
        await chat.quiet()
        assert chat.files() == [str(audio)]
        assert not any("SILENT" in reply for reply in chat.replies)
