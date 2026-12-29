"""Text a model writes beside its tool calls never exists outside a terminal: it is not stored, not shown and
not sent back, and dropping it leaves signed thinking and the cached prompt prefix valid."""

from itertools import pairwise
from types import SimpleNamespace

import pytest

from agent.transports.anthropic import AnthropicTransport
from agent.turn_failure_copy import site_copy
from persistence_assembly import open_persistence, profile_scope
from run_agent import AIAgent
from tests.fakes.fake_llm_provider import DropMidStream, FakeLLMServer, Text, ToolCall, write_hermes_home
from tests.fixtures.storage_read import conversation

LINES = ["I will look at the list first.", "Now looking once more at it.", "One last look at the list."]
FINAL = "Everything on the list is done."
CONTEXT = "Option A keeps the data, option B drops it."


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    with open_persistence(profile_scope(home=tmp_path)) as opened:
        yield opened


def _agent(store, server, platform="desktop", **kwargs):
    return AIAgent(**{"api_key": "sk-fake-e2e", "provider": "custom", "model": "fake-model", "quiet_mode": True,
                      "skip_context_files": True, "skip_memory": True, "session_id": "s", "persistence": store,
                      "platform": platform, "base_url": server.base_url, "enabled_toolsets": ["todo"], **kwargs})


def _narration_in(value, lines=LINES):
    return [line for line in lines if line in str(value)]


def test_three_narrated_rounds_leave_no_trace_and_every_request_extends_the_last(tmp_path, store):
    script = [*(ToolCall("todo_list", {}, text=line) for line in LINES), Text(FINAL), Text("You are welcome.")]
    with FakeLLMServer(script) as server:
        write_hermes_home(tmp_path, server.base_url)
        _agent(store, server).run_conversation("check the list")
        stored = conversation(store, "s")
        _agent(store, server).run_conversation("thanks", conversation_history=stored)
        requests = [body["messages"] for body in server.main_requests()]

    assert _narration_in(stored) == []
    assert [row["content"] for row in stored if row["role"] == "assistant" and row.get("content")] == [FINAL]
    assert _narration_in(requests) == []
    assert len(requests) == 5
    for sent, following in pairwise(requests):
        assert following[1:len(sent)] == sent[1:]


@pytest.mark.parametrize("platform", ["cli", "tui", "acp", "api_server"])
def test_a_narrating_surface_streams_the_reply_as_it_is_written(tmp_path, store, platform):
    deltas = []
    with FakeLLMServer([ToolCall("todo_list", {}, text=LINES[0]), Text(FINAL * 5)]) as server:
        write_hermes_home(tmp_path, server.base_url)
        _agent(store, server, platform=platform, stream_delta_callback=deltas.append).run_conversation("check")
    texts = [text for text in deltas if text]

    assert len(texts) > 15 and LINES[0] in "".join(texts) and "".join(texts).endswith(FINAL * 5)


@pytest.mark.parametrize("platform", ["desktop", "gui", "ios", "telegram", "discord"])
def test_elsewhere_the_reply_is_delivered_once_it_is_known_to_be_the_reply(tmp_path, store, platform):
    deltas = []
    with FakeLLMServer([ToolCall("todo_list", {}, text=LINES[0]), Text(FINAL)]) as server:
        write_hermes_home(tmp_path, server.base_url)
        _agent(store, server, platform=platform, stream_delta_callback=deltas.append).run_conversation("check")

    assert [text for text in deltas if text] == [FINAL]


def test_a_reply_that_cannot_be_followed_by_a_call_streams_from_its_first_words(tmp_path, store):
    deltas = []
    with FakeLLMServer([Text(FINAL)]) as server:
        write_hermes_home(tmp_path, server.base_url)
        result = _agent(store, server, enabled_toolsets=[], stream_delta_callback=deltas.append).run_conversation("hi")

    texts = [text for text in deltas if text]
    assert len(texts) > 2 and "".join(texts) == result["final_response"]


def _dropped_call(abort):
    return DropMidStream(text=LINES[0], after_chars=len(LINES[0]), tool="todo_list", abort=abort)


@pytest.mark.parametrize("abort", [False, True], ids=["clean-eof", "broken-transport"])
def test_a_stream_dropped_inside_a_call_is_retried_without_the_text_beside_it(tmp_path, store, abort):
    deltas, drops = [], 3 if abort else 1  # a broken transport is first retried twice under one API call
    with FakeLLMServer([*(_dropped_call(abort) for _ in range(drops)), Text(FINAL)]) as server:
        write_hermes_home(tmp_path, server.base_url)
        result = _agent(store, server, stream_delta_callback=deltas.append).run_conversation("check the list")
        requests = [body["messages"] for body in server.main_requests()]

    assert result["final_response"] == FINAL
    assert len(requests) == drops + 1 and requests[-1][-1] != requests[0][-1]
    assert _narration_in([requests, deltas, conversation(store, "s")]) == []
    assert [text for text in deltas if text] == [FINAL]


@pytest.mark.parametrize("abort", [False, True], ids=["clean-eof", "broken-transport"])
def test_a_call_that_drops_on_every_attempt_ends_with_the_failure_copy(tmp_path, store, abort):
    deltas = []
    with FakeLLMServer(lambda _: _dropped_call(abort)) as server:
        write_hermes_home(tmp_path, server.base_url)
        result = _agent(store, server, stream_delta_callback=deltas.append).run_conversation("check the list")
        requests = [body["messages"] for body in server.main_requests()]
        stored = conversation(store, "s")

    code = "stream_dropped_tool_call" if abort else "stream_closed_tool_call"
    assert result["final_response"] == site_copy(code, label="custom")
    assert len(requests) == (12 if abort else 4) and result["partial"]
    assert _narration_in([requests, deltas, stored, result["messages"]]) == []


def test_a_dropped_text_only_stream_is_still_stitched_into_the_reply(tmp_path, store):
    with FakeLLMServer([DropMidStream(text=LINES[0], after_chars=len(LINES[0])), Text(FINAL)]) as server:
        write_hermes_home(tmp_path, server.base_url)
        result = _agent(store, server).run_conversation("check the list")

    assert result["final_response"] == f"{LINES[0]}\n{FINAL}"


def _stop_after(agent, chars):
    fire, seen = agent._fire_stream_delta, []

    def watched(text):
        fire(text)
        seen.append(text)
        if len("".join(seen)) > chars:
            agent.interrupt()

    agent._fire_stream_delta = watched


def test_stop_during_the_final_reply_keeps_what_was_written(tmp_path, store):
    reply = FINAL * 3
    with FakeLLMServer([Text(reply, delay_per_chunk=0.3)]) as server:
        write_hermes_home(tmp_path, server.base_url)
        agent = _agent(store, server, stream_delta_callback=lambda _: None)
        _stop_after(agent, 24)
        result = agent.run_conversation("check the list")

    partial = result["final_response"]
    assert result["interrupted"] and 10 < len(partial) < len(reply) and reply.startswith(partial)
    assert conversation(store, "s")[-1]["content"] == partial


def test_stop_once_a_tool_call_has_begun_does_not_keep_the_text_beside_it(tmp_path, store):
    with FakeLLMServer([ToolCall("todo_list", {}, text=LINES[0]), Text(FINAL)]) as server:
        write_hermes_home(tmp_path, server.base_url)
        agent = _agent(store, server, stream_delta_callback=lambda _: None)
        agent.tool_gen_callback = lambda _: agent.interrupt()
        result = agent.run_conversation("check the list")

    assert result["interrupted"]
    assert _narration_in([result["final_response"], conversation(store, "s")]) == []


def test_an_empty_final_after_real_work_ends_with_the_last_line_written(tmp_path, store, monkeypatch):
    monkeypatch.setattr("agent.turn_empty_response.interruptible_backoff_sleep", lambda *args, **kwargs: None)
    missing = {"path": str(tmp_path / "missing.txt")}
    with FakeLLMServer([ToolCall("read_file", missing, text=LINES[0]), *(Text("") for _ in range(8))]) as server:
        write_hermes_home(tmp_path, server.base_url)
        result = _agent(store, server, enabled_toolsets=["file"]).run_conversation("read it")

    assert result["final_response"] == LINES[0]
    assert conversation(store, "s")[-1]["content"] == LINES[0]


def test_the_text_beside_a_question_card_is_shown_stored_and_replayed(tmp_path, store):
    shown = []
    script = [ToolCall("todo_list", {}, text=LINES[0]), ToolCall("clarify", {"questions": [{"question": "Which one?"}]}, text=CONTEXT),
              Text(FINAL)]
    with FakeLLMServer(script) as server:
        write_hermes_home(tmp_path, server.base_url)
        _agent(store, server, enabled_toolsets=["todo", "clarify"], clarify_callback=lambda *a, **k: "A",
               interim_assistant_callback=lambda text, **_: shown.append(text)).run_conversation("pick one")
        requests = [body["messages"] for body in server.main_requests()]

    stored = conversation(store, "s")
    assert shown == [CONTEXT]
    assert _narration_in(stored) == [] and CONTEXT in str(stored) and CONTEXT in str(requests[-1])


def test_a_queued_question_with_no_text_of_its_own_keeps_the_dropped_line_as_its_context(tmp_path, store):
    queued = []
    script = [ToolCall("todo_list", {}, text=CONTEXT), ToolCall("clarify", {"questions": [{"question": "Which one?"}]}),
              ToolCall("clarify", {"questions": [{"question": "And when?"}]}), Text(FINAL)]
    with FakeLLMServer(script) as server:
        write_hermes_home(tmp_path, server.base_url)
        agent = _agent(store, server, platform="cron", enabled_toolsets=["todo", "clarify"])
        agent.clarify_queue = lambda questions, details: queued.append(details)
        agent.run_conversation("pick one")
        requests = [body["messages"] for body in server.main_requests()]

    assert queued == [CONTEXT, ""]
    assert CONTEXT not in str(conversation(store, "s")) and CONTEXT not in str(requests)


def test_the_text_beside_an_approval_is_shown_and_stored_before_the_card(tmp_path, store, monkeypatch):
    from agent.interim_delivery import show_approval_context

    shown, at_card = [], []
    with FakeLLMServer([ToolCall("todo_list", {}, text=CONTEXT), Text(FINAL)]) as server:
        write_hermes_home(tmp_path, server.base_url)
        agent = _agent(store, server, interim_assistant_callback=lambda text, **_: shown.append(text))
        run_tools = agent._execute_tool_calls

        def asks_first(*args, **kwargs):
            show_approval_context(agent)
            at_card.append((list(shown), str(conversation(store, "s"))))
            return run_tools(*args, **kwargs)

        monkeypatch.setattr(agent, "_execute_tool_calls", asks_first)
        agent.run_conversation("remove it", hold_silence_reply=True)
        requests = [body["messages"] for body in server.main_requests()]

    assert at_card[0][0] == [CONTEXT] and CONTEXT in at_card[0][1]
    calls = [row for row in conversation(store, "s") if row.get("tool_calls")]
    assert [row["content"] for row in calls] == [CONTEXT]
    assert calls[0].get("display_kind") is None
    assert CONTEXT in str(requests[1])


def _call(name="todo_list", call_id="c1"):
    return {"id": call_id, "type": "function", "function": {"name": name, "arguments": "{}"}}


def test_old_hidden_narration_is_not_replayed_and_the_stored_rows_are_untouched(tmp_path, store):
    history = [
        {"role": "user", "content": "check the list"},
        {"role": "assistant", "content": LINES[0], "display_kind": "hidden", "tool_calls": [_call()]},
        {"role": "tool", "tool_call_id": "c1", "content": "{}"},
        {"role": "assistant", "content": CONTEXT, "display_kind": "hidden", "tool_calls": [_call("clarify", "c2")]},
        {"role": "tool", "tool_call_id": "c2", "content": "{}"},
        {"role": "assistant", "content": FINAL},
    ]
    with FakeLLMServer([ToolCall("todo_list", {}), Text("ok")]) as server:
        write_hermes_home(tmp_path, server.base_url)
        _agent(store, server).run_conversation("again", conversation_history=history)
        requests = [body["messages"] for body in server.main_requests()]

    assert _narration_in(requests) == [] and CONTEXT in str(requests)
    assert requests[1][:len(requests[0])] == requests[0]
    assert history[1]["content"] == LINES[0]


def _claude_agent():
    agent = AIAgent.__new__(AIAgent)
    agent.platform, agent.api_mode, agent.provider = "desktop", "anthropic_messages", "anthropic"
    agent.model, agent.base_url = "claude-opus-5-5", "https://api.anthropic.com"
    agent.verbose_logging, agent.stream_delta_callback, agent.reasoning_callback = False, None, None
    return agent


def _claude_row(agent, messages, *blocks):
    from agent.interim_delivery import drop_narration

    response = SimpleNamespace(content=[SimpleNamespace(**block) for block in blocks], stop_reason="tool_use")
    row = agent._build_assistant_message(AnthropicTransport().normalize_response(response), "tool_calls")
    drop_narration(agent, row, messages)
    messages += [row, {"role": "tool", "tool_call_id": row["tool_calls"][0]["id"], "content": "ok"}]


def _claude_wire(agent, messages):
    kwargs = AnthropicTransport().build_kwargs(
        agent.model, [{"role": "system", "content": "You help."}, *messages], base_url=agent.base_url,
        tools=[{"type": "function", "function": {"name": "todo_list", "parameters": {"type": "object"}}}])
    return kwargs["messages"]


def _thinking(n):
    return {"type": "thinking", "thinking": f"plan {n}", "signature": f"sig-{n}"}


def _use(n):
    return {"type": "tool_use", "id": f"toolu_{n}", "name": "todo_list", "input": {}}


def test_claude_signed_thinking_is_replayed_unchanged_and_the_prefix_only_grows():
    agent, messages = _claude_agent(), [{"role": "user", "content": "check the list"}]
    wires = []
    for n, line in enumerate(LINES):
        _claude_row(agent, messages, _thinking(n), {"type": "text", "text": line}, _use(n))
        wires.append(_claude_wire(agent, messages))

    assert _narration_in(messages) == [] and _narration_in(wires) == []
    for n in range(len(LINES)):
        assert wires[-1][1 + 2 * n]["content"] == [_thinking(n), _use(n)]
    for sent, following in pairwise(wires):
        assert following[:len(sent)] == sent


def test_claude_thinking_signed_after_the_dropped_text_goes_with_it():
    agent, messages = _claude_agent(), [{"role": "user", "content": "check the list"}]
    _claude_row(agent, messages, _thinking(0), {"type": "text", "text": LINES[0]}, _thinking(1), _use(0))

    assert _claude_wire(agent, messages)[1]["content"] == [_thinking(0), _use(0)]


def _codex_response(*items, status="completed"):
    return SimpleNamespace(output=list(items), status=status, model="gpt-5-codex",
                           usage=SimpleNamespace(input_tokens=8, output_tokens=5, total_tokens=13))


def _codex_message(text, phase, n=0):
    return SimpleNamespace(type="message", id=f"msg_{n}", role="assistant", phase=phase, status="completed",
                           content=[SimpleNamespace(type="output_text", text=text)])


def _codex_round(n, line):
    return _codex_response(
        SimpleNamespace(type="reasoning", id=f"rs_{n}", encrypted_content=f"sealed-{n}", status="completed",
                        summary=[SimpleNamespace(type="summary_text", text=f"plan {n}")]),
        _codex_message(line, "commentary", n),
        SimpleNamespace(type="function_call", id=f"fc_{n}", call_id=f"call_{n}", name="todo_list", arguments="{}",
                        status="completed"))


def _codex_turn(store, monkeypatch, responses):
    agent = _agent(store, SimpleNamespace(base_url="https://chatgpt.com/backend-api/codex"),
                   provider="openai-codex", model="gpt-5-codex", api_key="codex-token")
    shown, sent, script = [], [], iter(responses)
    agent.interim_assistant_callback = lambda text, **_: shown.append(text)

    def call(api_kwargs, *args, **kwargs):
        sent.append(api_kwargs["input"])
        return next(script)

    monkeypatch.setattr(agent, "_interruptible_api_call", call)
    monkeypatch.setattr(agent, "_interruptible_streaming_api_call", call)
    return agent.run_conversation("check the list"), shown, sent


def test_codex_commentary_leaves_no_trace_and_reasoning_still_replays_in_a_growing_prefix(store, monkeypatch):
    result, shown, sent = _codex_turn(store, monkeypatch, [
        *(_codex_round(n, line) for n, line in enumerate(LINES)),
        _codex_response(_codex_message(LINES[0], "commentary", 8), _codex_message(FINAL, "final_answer", 9))])

    assert result["final_response"] == FINAL
    assert shown == []
    assert _narration_in(conversation(store, "s")) == [] and _narration_in(sent) == []
    assert "plan 0" in str(conversation(store, "s"))
    kinds = [item.get("type") for item in sent[-1] if item.get("type")]
    assert [k for k in kinds if k != "message"] == ["reasoning", "function_call", "function_call_output"] * 3
    assert [item["encrypted_content"] for item in sent[-1] if item.get("type") == "reasoning"] == [
        "sealed-0", "sealed-1", "sealed-2"]
    for before, after in pairwise(sent):
        assert after[:len(before)] == before


def _codex_events(*items):
    for n, (item, pieces) in enumerate(items):
        yield SimpleNamespace(type="response.output_item.added", output_index=n, item=item)
        for piece in pieces:
            yield SimpleNamespace(type="response.output_text.delta", item_id=item.id, output_index=n, delta=piece)
        yield SimpleNamespace(type="response.output_item.done", output_index=n, item=item)
    yield SimpleNamespace(type="response.completed", response=SimpleNamespace(
        id="r", status="completed", usage=None, output=[], incomplete_details=None, error=None))


@pytest.mark.parametrize("phase,live", [("final_answer", ["Everything ", "is done."]), (None, []), ("commentary", [])])
def test_codex_text_streams_as_it_arrives_only_when_it_is_marked_the_final_answer(store, phase, live):
    from agent.codex_runtime import run_codex_stream

    deltas = []
    agent = _agent(store, SimpleNamespace(base_url="https://chatgpt.com/backend-api/codex"), provider="openai-codex",
                   model="gpt-5-codex", api_key="codex-token", stream_delta_callback=deltas.append)
    events = _codex_events((_codex_message("Everything is done.", phase), ["Everything ", "is done."]))
    client = SimpleNamespace(responses=SimpleNamespace(create=lambda **_: events))
    run_codex_stream(agent, {"model": "gpt-5-codex"}, client=client)

    assert deltas == live


def test_a_codex_response_that_is_only_commentary_is_asked_to_go_on(store, monkeypatch):
    result, shown, sent = _codex_turn(store, monkeypatch, [
        _codex_response(_codex_message(LINES[0], "commentary")), _codex_response(_codex_message(FINAL, "final_answer"))])

    assert result["final_response"] == FINAL
    assert shown == [] and _narration_in(conversation(store, "s")) == [] and _narration_in(sent) == []
    assert sent[1] != sent[0]


def test_a_codex_app_server_turn_stores_only_its_last_message():
    from agent.interim_delivery import drop_codex_narration

    agent = AIAgent.__new__(AIAgent)
    agent.platform = "ios"
    rows = [{"role": "assistant", "content": LINES[0]}, {"role": "assistant", "content": None, "tool_calls": [_call()]},
            {"role": "tool", "tool_call_id": "c1", "content": "ok"}, {"role": "assistant", "content": FINAL}]
    turn = SimpleNamespace(projected_messages=rows, final_text=FINAL)

    drop_codex_narration(agent, turn)

    assert turn.projected_messages == rows[1:]
