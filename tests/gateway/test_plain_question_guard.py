from __future__ import annotations

import asyncio
import importlib
from itertools import pairwise
from types import SimpleNamespace
from unittest.mock import patch

import pytest

import run_agent
from gateway.config import Platform, PlatformConfig, StreamingConfig
from gateway.platforms.base import SendResult
from gateway.session import SessionSource
from tests.gateway.test_run_progress_topics import ProgressCaptureAdapter, _make_runner
from approval import clarify_gateway
from terminal_backends.environment import get_activity_callback

SESSION_KEY = "agent:main:slack:dm:D1"
QUESTION = "Should I run it now?"
ASKING = f"I prepared the migration.\n\n{QUESTION}"
SLACK_WITH_CONTEXT = {"platforms": {"slack": {"compact_replies": False}}}


class ButtonAdapter(ProgressCaptureAdapter):
    renders_clarify_buttons = True

    def __init__(self, platform=Platform.SLACK, answers=()):
        super().__init__(platform)
        self.answers = list(answers)
        self.cards: list[dict] = []

    async def send_clarify(self, chat_id, question, choices, clarify_id, session_key, metadata=None):
        self.cards.append({"question": question.splitlines()[0], "choices": choices,
                           "sent_before": [sent["content"] for sent in self.sent]})
        answer = self.answers.pop(0)
        asyncio.get_running_loop().call_soon(answer, clarify_id, session_key)
        return SendResult(success=True, message_id=clarify_id)


class DeadAdapter(ButtonAdapter):
    async def send(self, chat_id, content, reply_to=None, metadata=None):
        return SendResult(success=False, error="channel_not_found")

    async def send_clarify(self, chat_id, question, choices, clarify_id, session_key, metadata=None):
        self.cards.append({"question": question})
        return SendResult(success=False, error="channel_not_found")


def picks(text):
    return lambda clarify_id, _session_key: clarify_gateway.resolve_gateway_clarify(clarify_id, text)


def dismisses(_clarify_id, session_key):
    clarify_gateway.clear_session(session_key)


def never_answers(_clarify_id, _session_key):
    return None


def _model_response(content):
    message = SimpleNamespace(content=content, tool_calls=None)
    return SimpleNamespace(choices=[SimpleNamespace(message=message, finish_reason="stop")],
                           model="test/model", usage=None)


def scripted_agent(*replies, streams=False):
    class ScriptedAgent(run_agent.AIAgent):
        requests: list[list[dict]] = []
        script = list(replies)

        def __init__(self, **kwargs):
            kwargs.update(api_key="test-key", base_url="https://example.invalid/v1", provider="openai-compat",
                          model="test/model", quiet_mode=True, skip_memory=True, skip_context_files=True)
            with (patch("model_tools.get_tool_definitions", return_value=[]),
                  patch("model_tools.check_toolset_requirements", return_value={}),
                  patch("agent.process_bootstrap.OpenAI")):
                super().__init__(**kwargs)
            self._cached_system_prompt = "stable test prompt"
            self._disable_streaming = not streams
            self.compression_enabled = False
            self.save_trajectories = False

        def _next(self, api_kwargs):
            type(self).requests.append([{"role": m["role"], "content": m["content"]}
                                        for m in api_kwargs["messages"]])
            return type(self).script.pop(0)

        def _interruptible_api_call(self, api_kwargs):
            return _model_response(self._next(api_kwargs))

        def _interruptible_streaming_api_call(self, api_kwargs, **_kwargs):
            reply = self._next(api_kwargs)
            self._fire_stream_delta(reply)
            return _model_response(reply)

    return ScriptedAgent


def _source(**overrides):
    fields = {"platform": Platform.SLACK, "chat_id": "D1", "chat_type": "dm", "user_id": "U1", **overrides}
    return SessionSource(**fields)


async def _run_turn(monkeypatch, tmp_path, agent_cls, adapter, *, config=None, source=None, **turn):
    import hermes_yaml as yaml

    config = config or {}
    (tmp_path / "config.yaml").write_text(yaml.safe_dump(config), encoding="utf-8")
    monkeypatch.setattr(run_agent, "AIAgent", agent_cls)
    runner = _make_runner(adapter)
    if "streaming" in config:
        runner.config.streaming = StreamingConfig.from_dict(config["streaming"])
    gateway_run = importlib.import_module("gateway.run")
    monkeypatch.setattr(gateway_run, "_hermes_home", tmp_path)
    monkeypatch.setattr(gateway_run, "_resolve_runtime_agent_kwargs", lambda: {"api_key": "test-key"})
    turn.setdefault("inbound_message_id", "m-1")
    return await asyncio.wait_for(runner._run_agent(
        message="hello", context_prompt="", history=[], source=source or _source(),
        session_id="sess-question", session_key=SESSION_KEY, **turn), 60)


def _assert_alternates(messages):
    roles = [m["role"] for m in messages if m["role"] != "system"]
    assert all(before != after for before, after in pairwise(roles)), roles


@pytest.mark.asyncio
async def test_a_plain_text_question_becomes_a_card_and_the_turn_resumes_with_the_answer(monkeypatch, tmp_path):
    agent_cls = scripted_agent(ASKING, "Ran it.")
    adapter = ButtonAdapter(answers=[picks("yes please")])

    result = await _run_turn(monkeypatch, tmp_path, agent_cls, adapter, config={"display": SLACK_WITH_CONTEXT})

    assert result["final_response"] == "Ran it."
    assert adapter.cards == [{"question": QUESTION, "choices": None,
                              "sent_before": ["I prepared the migration."]}]
    assert [sent["content"] for sent in adapter.sent] == ["I prepared the migration."]
    first, second = agent_cls.requests
    assert second[:len(first)] == first
    assert [m["role"] for m in second[len(first):]] == ["assistant", "user"]
    assert second[-2]["content"] == ASKING
    assert "yes please" in second[-1]["content"]
    _assert_alternates(second)


@pytest.mark.asyncio
@pytest.mark.parametrize("second_option, answer, shown", [
    ("Production (recommended)", "Production (Recommended)", ["Production (Recommended)", "Staging"]),
    ("Production", "Production", ["Staging", "Production"]),
])
async def test_listed_options_become_card_choices(monkeypatch, tmp_path, second_option, answer, shown):
    agent_cls = scripted_agent(f"Where should I deploy?\n1. Staging\n2. {second_option}", "Deploying.")
    adapter = ButtonAdapter(answers=[picks(answer)])

    result = await _run_turn(monkeypatch, tmp_path, agent_cls, adapter)

    assert result["final_response"] == "Deploying."
    assert [(card["question"], card["choices"]) for card in adapter.cards] == [("Where should I deploy?", shown)]
    assert adapter.sent == []
    note = agent_cls.requests[1][-1]["content"]
    assert "Production" in note and "(Recommended)" not in note


@pytest.mark.asyncio
async def test_more_options_than_a_clarify_call_allows_all_reach_the_card(monkeypatch, tmp_path):
    names = ["Alder", "Birch", "Cedar", "Doum", "Elm", "Fir"]
    listed = "\n".join(f"{n}. {name}" for n, name in enumerate(names, start=1))
    adapter = ButtonAdapter(answers=[picks("Fir")])

    await _run_turn(monkeypatch, tmp_path, scripted_agent(f"{listed}\nWhich one?", "Fir it is."), adapter)

    assert [card["choices"] for card in adapter.cards] == [names]


@pytest.mark.asyncio
async def test_a_long_question_is_split_like_a_clarify_call(monkeypatch, tmp_path):
    detail = "The old index covers only the tenant column, so every report scans the whole table " * 2
    asking = f"{detail.strip()}. Should I add the new index?"
    adapter = ButtonAdapter(answers=[picks("yes")])

    await _run_turn(monkeypatch, tmp_path, scripted_agent(asking, "Added."), adapter,
                    config={"display": SLACK_WITH_CONTEXT})

    assert adapter.cards[0]["question"] == "Should I add the new index?"
    assert adapter.cards[0]["sent_before"] == [f"{detail.strip()}."]


@pytest.mark.asyncio
async def test_a_secret_in_the_question_never_reaches_the_chat_but_the_pick_maps_back(monkeypatch, tmp_path):
    secret = "ghp_" + "a1B2c3D4e5" * 4
    asking = f"I found the token {secret} in the repo.\n\nWhich token should I keep?\n1. {secret}\n2. A new one"
    adapter = ButtonAdapter(answers=[])
    adapter.answers = [lambda clarify_id, key: picks(adapter.cards[0]["choices"][0])(clarify_id, key)]
    agent_cls = scripted_agent(asking, "Kept.")

    await _run_turn(monkeypatch, tmp_path, agent_cls, adapter)

    assert secret not in str(adapter.cards) and secret not in str(adapter.sent)
    assert secret in agent_cls.requests[1][-1]["content"]


@pytest.mark.asyncio
@pytest.mark.parametrize("answer", [picks(clarify_gateway.SKIPPED), dismisses, never_answers],
                         ids=["skipped", "cancelled", "timed_out"])
async def test_a_card_without_an_answer_resumes_the_turn_saying_so(monkeypatch, tmp_path, answer):
    monkeypatch.setattr(clarify_gateway, "get_clarify_timeout", lambda: 1)
    agent_cls = scripted_agent(ASKING, "I will wait.")
    adapter = ButtonAdapter(answers=[answer])

    result = await _run_turn(monkeypatch, tmp_path, agent_cls, adapter)

    assert result["final_response"] == "I will wait."
    assert "no answer" in agent_cls.requests[1][-1]["content"]


@pytest.mark.asyncio
async def test_a_card_that_cannot_be_delivered_leaves_the_reply_as_text(monkeypatch, tmp_path):
    agent_cls = scripted_agent(ASKING)
    adapter = DeadAdapter()

    result = await _run_turn(monkeypatch, tmp_path, agent_cls, adapter)

    assert result["final_response"] == ASKING
    assert len(agent_cls.requests) == 1


@pytest.mark.asyncio
async def test_a_bot_that_keeps_asking_gets_three_cards_then_plain_text(monkeypatch, tmp_path):
    agent_cls = scripted_agent(*[QUESTION] * 4)
    adapter = ButtonAdapter(answers=[picks("yes")] * 3)

    result = await _run_turn(monkeypatch, tmp_path, agent_cls, adapter)

    assert len(adapter.cards) == 3
    assert result["final_response"] == QUESTION


@pytest.mark.asyncio
@pytest.mark.parametrize("reply", [
    "I ran the migration and checked the row counts.",
    "I ran the migration. Anything else?",
    "Why was it slow? A missing index. I added it.",
    "Run:\n```\nmake check ?\n```",
])
async def test_a_reply_that_does_not_ask_is_delivered_untouched(monkeypatch, tmp_path, reply):
    adapter = ButtonAdapter()

    result = await _run_turn(monkeypatch, tmp_path, scripted_agent(reply), adapter)

    assert adapter.cards == [] and result["final_response"] == reply


@pytest.mark.asyncio
@pytest.mark.parametrize("turn, source, config", [
    ({"persist_user_display_kind": "internal_notification"}, {}, {}),
    ({"scheduled_heartbeat": True}, {}, {}),
    ({"inbound_message_id": None}, {}, {}),
    ({}, {"is_bot": True}, {}),
    ({}, {"user_id": None}, {}),
    ({}, {}, {"display": {"clarify_guard": False}}),
    ({}, {}, {"display": {"platforms": {"slack": {"clarify_guard": "off"}}}}),
], ids=["internal", "heartbeat", "synthetic-prompt", "bot-author", "no-author", "off", "off-for-platform"])
async def test_a_turn_with_nobody_to_ask_keeps_the_reply_as_text(monkeypatch, tmp_path, turn, source, config):
    adapter = ButtonAdapter()

    result = await _run_turn(monkeypatch, tmp_path, scripted_agent(ASKING), adapter,
                             source=_source(**source), config=config, **turn)

    assert adapter.cards == [] and result["final_response"] == ASKING


@pytest.mark.asyncio
async def test_a_platform_override_turns_the_guard_back_on(monkeypatch, tmp_path):
    config = {"display": {"clarify_guard": False, "platforms": {"slack": {"clarify_guard": True}}}}
    adapter = ButtonAdapter(answers=[picks("yes")])

    await _run_turn(monkeypatch, tmp_path, scripted_agent(ASKING, "Ran it."), adapter, config=config)

    assert len(adapter.cards) == 1


@pytest.mark.asyncio
async def test_the_local_chat_is_unchanged(monkeypatch, tmp_path):
    adapter = ButtonAdapter(Platform.LOCAL)

    result = await _run_turn(monkeypatch, tmp_path, scripted_agent(ASKING), adapter,
                             source=_source(platform=Platform.LOCAL))

    assert adapter.cards == [] and result["final_response"] == ASKING


@pytest.mark.asyncio
async def test_an_adapter_that_cannot_draw_buttons_keeps_the_reply_as_text(monkeypatch, tmp_path):
    adapter = ProgressCaptureAdapter(Platform.SLACK)

    result = await _run_turn(monkeypatch, tmp_path, scripted_agent(ASKING), adapter)

    assert adapter.sent == [] and result["final_response"] == ASKING


@pytest.mark.asyncio
async def test_an_already_streamed_explanation_is_not_sent_twice(monkeypatch, tmp_path):
    config = {"streaming": {"enabled": True, "edit_interval": 0.01},
              "display": {"platforms": {"slack": {"streaming": True, "compact_replies": False}}}}
    adapter = ButtonAdapter(answers=[picks("yes")])

    await _run_turn(monkeypatch, tmp_path, scripted_agent(ASKING, "Ran it.", streams=True), adapter, config=config)

    assert [card["question"] for card in adapter.cards] == [QUESTION]
    shown = [sent["content"] for sent in adapter.sent]
    assert sum("I prepared the migration." in text for text in shown) == 1, shown
    assert any("I prepared the migration." in text for text in adapter.cards[0]["sent_before"])


def _guard_turn(adapter, *, consumer=None, **ctx):
    asked: list[list[dict]] = []
    sent: list[str] = []

    def ask(questions):
        asked.append(questions)
        return {"answers": {"q0": "yes"}, "outcome": "submitted"}

    fields = {"persist_user_display_kind": None, "scheduled_heartbeat": False, "mute_notification_reply": False,
              "inbound_message_id": "m-1", "source": _source(), "user_config": {}, "_status_adapter": adapter,
              "_status_chat_id": "D1", "_status_thread_metadata": {}, "_run_still_current": lambda: True, **ctx}

    def schedule(coro, _message):
        coro.close()
        sent.append("context")

    turn = SimpleNamespace(_ctx=SimpleNamespace(**fields), _approval_owner=None, _clarify_callback_sync=ask,
                           _stream_consumer=lambda: consumer, _schedule=schedule)
    return turn, asked, sent


def test_text_streamed_only_to_an_observer_is_still_sent_to_the_chat():
    from gateway.run_turn_question_guard import question_guard_for

    turn, asked, sent = _guard_turn(ButtonAdapter(), consumer=SimpleNamespace(stream_deltas_enabled=False),
                                   user_config={"display": SLACK_WITH_CONTEXT})

    note = question_guard_for(turn)(ASKING, True)

    assert "yes" in note and len(asked) == 1 and sent == ["context"]


def test_a_muted_turn_gets_no_guard():
    from gateway.run_turn_question_guard import question_guard_for

    turn, _asked, _sent = _guard_turn(ButtonAdapter(), mute_notification_reply=True)

    assert question_guard_for(turn) is None


@pytest.mark.parametrize("ops, cards", [(("send", "prompt"), 1), (("send",), 0)])
def test_a_relay_chat_is_asked_only_when_the_connector_draws_prompts(ops, cards):
    from gateway.relay.adapter import RelayAdapter
    from gateway.run_turn_question_guard import question_guard_for
    from tests.gateway.relay.stub_connector import StubConnector
    from tests.gateway.relay.test_relay_interactive import make_desc

    descriptor = make_desc(platform="slack", supported_ops=ops)
    adapter = RelayAdapter(PlatformConfig(), descriptor, transport=StubConnector(descriptor))
    turn, asked, _sent = _guard_turn(adapter)

    question_guard_for(turn)(QUESTION, False)

    assert len(asked) == cards


@pytest.mark.asyncio
async def test_options_the_guard_rejected_are_not_read_again_for_the_card(monkeypatch, tmp_path):
    asking = "Why did it fail?\n1. The cache key\n2. The locale\nWant me to fix it?"
    adapter = ButtonAdapter(answers=[picks("yes")])

    await _run_turn(monkeypatch, tmp_path, scripted_agent(asking, "Fixed."), adapter)

    assert [card["choices"] for card in adapter.cards] == [None]


def _direct_agent(*replies, guard=None):
    agent = scripted_agent(*replies)()
    if guard is not None:
        agent.plain_question_guard = guard
    return agent


def test_an_unattended_run_records_the_open_question_and_never_blocks():
    agent = _direct_agent(ASKING, "All done.")

    asked = agent.run_conversation("nightly report")
    answered = agent.run_conversation("carry on")

    assert asked["final_response"] == ASKING and asked["open_question"] == QUESTION
    assert "open_question" not in answered


@pytest.mark.parametrize("outcome", [None, RuntimeError("card service down")], ids=["declined", "raised"])
def test_a_guard_that_does_not_ask_leaves_the_reply_and_records_the_question(outcome):
    def guard(_text, _already_streamed):
        if outcome:
            raise outcome
        return outcome

    result = _direct_agent(ASKING, guard=guard).run_conversation("go")

    assert result["final_response"] == ASKING and result["open_question"] == QUESTION


def test_the_answered_question_is_stored_before_the_next_model_call():
    stored: list[list[tuple]] = []
    agent = _direct_agent(ASKING, "Ran it.", guard=lambda text, _streamed: "[answer: yes]" if "?" in text else None)
    agent._flush_messages_to_session_db = lambda messages, *_a: stored.append(
        [(m["role"], m["content"]) for m in messages])
    emitted: list[str] = []
    agent.interim_assistant_callback = lambda text, **_kw: emitted.append(text)

    result = agent.run_conversation("go")

    assert [("assistant", ASKING), ("user", "[answer: yes]")] in [rows[-2:] for rows in stored]
    assert emitted == [] and "open_question" not in result
    assert not any(key.startswith("_") and key.endswith("synthetic") for key in result["messages"][-2])


def test_waiting_on_the_card_keeps_the_turn_marked_active():
    seen: list[str] = []

    def guard(_text, _already_streamed):
        get_activity_callback()("waiting for user clarify response")
        seen.append(agent.get_activity_summary()["last_activity_desc"])

    agent = _direct_agent(ASKING, guard=guard)
    agent.run_conversation("go")

    assert seen == ["waiting for user clarify response"]


@pytest.mark.parametrize("state, message", [
    ({"_interrupt_requested": True}, {}),
    ({}, {"display_kind": "hidden"}),
    ({"_hold_stream": True}, {}),
], ids=["interrupted", "hidden", "held-by-a-plugin"])
def test_a_reply_the_user_may_not_see_yet_is_never_asked(monkeypatch, state, message):
    from agent.turn_stop_gates import apply_stop_gates

    monkeypatch.setenv("HERMES_VERIFY_ON_STOP", "0")
    asked: list[str] = []
    agent = SimpleNamespace(session_id="s", plain_question_guard=lambda text, _streamed: asked.append(text),
                            _interim_content_was_streamed=lambda _text: False,
                            _flush_messages_to_session_db=lambda *_a: None, _touch_activity=lambda _d: None,
                            **state)

    verdict = apply_stop_gates(
        agent, {"role": "assistant", "content": ASKING, **message}, final_response=ASKING,
        messages=[{"role": "user", "content": "go"}], conversation_history=[],
        pending_verification_response=None, pending_verification_response_previewed=False)

    assert asked == [] and verdict.continue_turn is False
