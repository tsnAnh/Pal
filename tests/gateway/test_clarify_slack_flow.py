from __future__ import annotations

import asyncio
import importlib
import json
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock

import pytest

import run_agent
from agent.i18n import t
from gateway.config import Platform
from gateway.session import SessionSource
from tests.fakes.fake_llm_provider import FakeLLMServer, Text, ToolCall
from tests.gateway.test_run_progress_topics import _make_runner
from tests.gateway.test_slack_clarify_buttons import _attach_auth_runner, _make_adapter
from tests.waiting import async_wait_until
from approval import clarify_gateway
from tools.clarify_tool import clarify_tool

THREAD = "100.000"
SKIP = "hermes_clarify_skip"
SIX = ["Alder", "Birch", "Cedar", "Doum", "Elm", "Fir"]


def _asking_agent(questions, results):
    class AskingAgent:
        def __init__(self, **_kwargs):
            self.tools = []

        def run_conversation(self, *_args, **_kwargs):
            results.append(json.loads(clarify_tool(questions, callback=self.clarify_callback)))
            return {"final_response": "Done.", "messages": [], "api_calls": 1}

    return AskingAgent


class Chat:
    def __init__(self, adapter, *, reject_cards):
        self.adapter = adapter
        self.reject_cards = reject_cards
        self.cards: list[dict] = []
        self.texts: list[dict] = []
        self.results: list[dict] = []
        self.registered: list[str] = []
        self.log: list[str] = []
        self.session_key = f"agent:main:slack:group:C1:{THREAD}"

    async def post(self, **kwargs):
        if any(block["type"] == "actions" for block in kwargs.get("blocks") or ()):
            if self.reject_cards:
                raise RuntimeError("channel_not_found")
            ts = f"{200 + len(self.cards)}.000"
            self.cards.append({**kwargs, "ts": ts})
            self.log.append(f"card {len(self.cards)}")
            return {"ts": ts, "channel": kwargs["channel"]}
        self.texts.append(kwargs)
        return {"ts": f"{900 + len(self.texts)}.000", "channel": kwargs["channel"]}

    async def card(self, number):
        await async_wait_until(
            lambda: len(self.cards) >= number
            and self.adapter._clarify_resolved.get(self.cards[number - 1]["ts"]) is False,
            what=f"clarify card {number}")
        return self.cards[number - 1]

    async def tap(self, number, label):
        card = await self.card(number)
        assert len(self.cards) == number
        wanted = SKIP if label == "Skip" else None
        element = next(item for item in _elements(card)
                       if item["action_id"] == wanted or (wanted is None and _label(item).startswith(label)))
        await self._click(number, card, element)

    async def choose(self, number, label):
        card = await self.card(number)
        select = next(item for item in _elements(card) if item["type"] == "static_select")
        option = next(item for item in select["options"] if item["text"]["text"].endswith(label))
        await self._click(number, card, {"action_id": select["action_id"], "selected_option": option})

    async def _click(self, number, card, action):
        self.log.append(f"answer {number}")
        await self.adapter._handle_clarify_action(
            AsyncMock(),
            {"message": {"ts": card["ts"], "blocks": card["blocks"]}, "channel": {"id": "C1"},
             "user": {"id": "U1", "name": "an"}, "team": {"id": "T1"}},
            action)


def _elements(card):
    return [item for block in card["blocks"] if block["type"] == "actions" for item in block["elements"]]


def _label(element):
    return (element.get("text") or {}).get("text", "")


def _section(card):
    return "".join(block["text"]["text"] for block in card["blocks"] if block["type"] == "section")


def _action_ids(card):
    return [element["action_id"] for element in _elements(card)]


def _choice_labels(card):
    return [_label(item) for item in _elements(card) if item["action_id"].startswith("hermes_clarify_choice_")]


@asynccontextmanager
async def slack_turn(monkeypatch, tmp_path, questions, *, reject_cards=False, provider=None):
    adapter = _make_adapter()
    _attach_auth_runner(adapter)
    chat = Chat(adapter, reject_cards=reject_cards)
    adapter._team_clients["T1"].chat_postMessage = AsyncMock(side_effect=chat.post)
    real_register = clarify_gateway.register

    def register(*args, **kwargs):
        chat.registered.append(kwargs["question"])
        return real_register(*args, **kwargs)

    monkeypatch.setattr(clarify_gateway, "register", register)
    monkeypatch.setattr(clarify_gateway, "get_clarify_timeout", lambda: 20)
    runtime = {"api_key": "test-key"}
    if provider is None:
        monkeypatch.setattr(run_agent, "AIAgent", _asking_agent(questions, chat.results))
    else:
        runtime |= {"base_url": provider.base_url, "provider": "custom", "api_mode": "chat_completions"}
    gateway_run = importlib.import_module("gateway.run")
    monkeypatch.setattr(gateway_run, "_hermes_home", tmp_path)
    monkeypatch.setattr(gateway_run, "_resolve_runtime_agent_kwargs", lambda: runtime)
    source = SessionSource(platform=Platform.SLACK, chat_id="C1", chat_type="group", user_id="U1",
                           thread_id=THREAD)
    turn = asyncio.ensure_future(_make_runner(adapter)._run_agent(
        message="hello", context_prompt="", history=[], source=source, session_id="sess-slack-clarify",
        session_key=chat.session_key, inbound_message_id="m-1"))
    try:
        yield chat
        await asyncio.wait_for(turn, 30)
    finally:
        clarify_gateway.clear_session(chat.session_key)
        if not turn.done():
            await asyncio.wait_for(turn, 30)


def _statuses(chat):
    return [(response["status"], response["user_response"]) for response in chat.results[0]["responses"]]


@pytest.mark.asyncio
async def test_every_question_is_a_card_with_buttons_and_no_typed_hint(monkeypatch, tmp_path):
    listed = "\n".join(f"{n}. {name}" for n, name in enumerate(SIX, start=1))
    questions = [
        {"question": "Which host?", "choices": ["Pi", "Mac"]},
        {"question": "Which environment?\n1. Staging\n2. Production"},
        {"question": f"Pick a tree:\n{listed}\nOr tell me another."},
        {"question": "What should the title be?"},
        {"question": "Paste the output of these steps:\n1. ls\n2. pwd"},
    ]

    async with slack_turn(monkeypatch, tmp_path, questions) as chat:
        await chat.tap(1, "Pi")
        await chat.tap(2, "Production")
        await chat.choose(3, "Fir")
        await chat.tap(4, "Skip")
        await chat.tap(5, "Skip")

    assert len(chat.cards) == 5
    assert not any('Reply \\"skip\\"' in json.dumps(card) for card in chat.cards)
    assert [t("gateway.clarify.skip_hint") in text for text in chat.registered] == [False] * 5
    assert _choice_labels(chat.cards[1]) == ["Staging", "Production"]
    assert "Which environment?" in _section(chat.cards[1]) and "Staging" not in _section(chat.cards[1])
    assert "hermes_clarify_select" in _action_ids(chat.cards[2])
    assert "Pick a tree:" in _section(chat.cards[2]) and "Or tell me another." in _section(chat.cards[2])
    assert _choice_labels(chat.cards[3]) == []
    assert _choice_labels(chat.cards[4]) == [] and "2. pwd" in _section(chat.cards[4])
    assert chat.registered[1] == "Which environment?"
    assert _statuses(chat) == [("answered", "Pi"), ("answered", "Production"), ("answered", "Fir"),
                               ("skipped", None), ("skipped", None)]


@pytest.mark.asyncio
@pytest.mark.parametrize(("lead", "details"), [
    ("Which AI provider?", None),
    ("Pick one:", None),
    ("I compared two providers.\n\nOpenRouter routes to many models.\n\nWhich AI provider?", "I compared two providers."),
])
async def test_a_model_call_with_hand_typed_options_reaches_slack_as_buttons(monkeypatch, tmp_path, lead, details):
    asked = {"questions": [{"question": f"{lead}\n1. OpenRouter\n2. Anthropic"}]}

    with FakeLLMServer([ToolCall("clarify", asked), Text("Done.")]) as provider:
        async with slack_turn(monkeypatch, tmp_path, [], provider=provider) as chat:
            await chat.tap(1, "Anthropic")
        answered = json.loads(provider.main_requests()[1]["messages"][-1]["content"])
    posted = [str(message.get("text")) for message in chat.texts]

    assert _choice_labels(chat.cards[0]) == ["OpenRouter", "Anthropic"]
    assert {"hermes_clarify_other", SKIP} <= set(_action_ids(chat.cards[0]))
    assert not any("1. OpenRouter" in text for text in posted)
    assert details is None or any(details in text for text in posted)
    assert answered["responses"][0]["user_response"] == "Anthropic"


@pytest.mark.asyncio
async def test_every_card_offers_other_and_skip_and_skip_moves_on(monkeypatch, tmp_path):
    questions = [{"question": "Which host?", "choices": ["Pi", "Mac"]}, {"question": "What title?"}]

    async with slack_turn(monkeypatch, tmp_path, questions) as chat:
        await chat.tap(1, "Skip")
        await chat.tap(2, "Skip")

    for card in chat.cards:
        assert {"hermes_clarify_other", SKIP} <= set(_action_ids(card))
    assert chat.log == ["card 1", "answer 1", "card 2", "answer 2"]
    assert chat.results[0]["outcome"] == "submitted"
    assert _statuses(chat) == [("skipped", None), ("skipped", None)]


@pytest.mark.asyncio
async def test_a_batch_posts_one_card_at_a_time_in_the_same_thread(monkeypatch, tmp_path):
    questions = [{"question": f"Question {n}?", "choices": ["Yes", "No"]} for n in (1, 2, 3)]

    async with slack_turn(monkeypatch, tmp_path, questions) as chat:
        for number in (1, 2, 3):
            await chat.tap(number, "Yes")

    assert chat.log == ["card 1", "answer 1", "card 2", "answer 2", "card 3", "answer 3"]
    assert [card["thread_ts"] for card in chat.cards] == [THREAD] * 3


@pytest.mark.asyncio
async def test_the_recommended_option_comes_first_and_is_marked(monkeypatch, tmp_path):
    questions = [
        {"question": "Which host?", "choices": ["Pi", "Mac"]},
        {"question": "Which environment?\n1. Staging\n2. Production", "default": "production"},
        {"question": "Which branch?\n1. main\n2. release (recommended)"},
        {"question": "Which region?\n1. Asia\n2. Europe", "default": "wherever is cheapest"},
    ]

    async with slack_turn(monkeypatch, tmp_path, questions) as chat:
        for number, label in enumerate(("Pi", "Production", "release", "Asia"), start=1):
            await chat.tap(number, label)

    assert [_choice_labels(card) for card in chat.cards] == [
        ["Pi (Recommended)", "Mac"], ["Production (Recommended)", "Staging"],
        ["release (Recommended)", "main"], ["Asia", "Europe"]]
    assert [card["blocks"][1]["elements"][0].get("style") for card in chat.cards] == [
        "primary", "primary", "primary", None]
    assert "Suggested" not in _section(chat.cards[1])
    assert "(Suggested: wherever is cheapest)" in _section(chat.cards[3])
    assert [answer for _status, answer in _statuses(chat)] == ["Pi", "Production", "release", "Asia"]


@pytest.mark.asyncio
async def test_a_card_slack_rejects_is_asked_as_text_with_the_skip_hint(monkeypatch, tmp_path):
    questions = [{"question": "Which host?", "choices": ["Pi", "Mac"]}]

    async with slack_turn(monkeypatch, tmp_path, questions, reject_cards=True) as chat:
        entry = await async_wait_until(
            lambda: chat.texts and clarify_gateway.get_pending_for_session(
                chat.session_key, include_choice_prompts=True), what="plain-text question")
        assert clarify_gateway.resolve_gateway_clarify(entry.clarify_id, clarify_gateway.SKIPPED)

    assert chat.cards == []
    assert t("gateway.clarify.skip_hint") in chat.texts[0]["text"]
    assert chat.registered == ["Which host?"]
    assert _statuses(chat) == [("skipped", None)]
