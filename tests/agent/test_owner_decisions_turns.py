"""A decision the owner gave a bot on one surface is visible on every surface and checked before asking."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from gateway.audience.posture import MEMBER_MARKER
from gateway.session_context import clear_session_vars, set_session_vars
from persistence_assembly import open_persistence, profile_scope
from run_agent import AIAgent
from tests.fakes.fake_llm_provider import MODEL_ID, FakeLLMServer, Text, ToolCall, write_hermes_home
from tools.owner_decisions import DecisionStore

LABEL = "Owner decisions already given (do not ask again unless the owner changes his mind):"
OWNER = "U0OWNER"
HANDOFF = ("Message from 🤖 Chief of staff (@chief): Build the first unit.\n"
           "Owner decisions:\n- AI provider: OpenRouter\n- Platform: iOS\n")


class Bot:
    def __init__(self, home: Path, server: FakeLLMServer):
        self.home, self.server = home, server
        self.db = open_persistence(profile_scope(home=home))
        self.asked: list[list[dict]] = []
        self.answers: dict[str, str] = {}
        self.responders: set[str] | None = None

    def _clarify(self, questions):
        self.asked.append(questions)
        reply = {"answers": {q["qid"]: self.answers.get(q["question"], "yes") for q in questions},
                 "outcome": "submitted"}
        if self.responders is not None:
            reply["answered_by"] = {q["qid"]: self.responders for q in questions}
        return reply

    def turn(self, platform: str, message: str, *script, author=None, session_key=None, actor=OWNER,
             typed=None, synthetic=False, message_id=None) -> dict:
        self.server.push(*script)
        before = len(self.server.main_requests())
        agent = AIAgent(
            api_key="sk-fake-e2e", base_url=self.server.base_url, provider="custom", model=MODEL_ID,
            enabled_toolsets=["clarify", "decisions"], quiet_mode=True, skip_context_files=True, skip_memory=True,
            save_trajectories=False, platform=platform, persistence=self.db,
            session_id=f"s-{platform}-{before}", clarify_callback=self._clarify,
        )
        local = platform in {"desktop", "cron"}
        tokens = set_session_vars(
            platform="local" if local else platform, user_id=actor, chat_type="dm" if local else "group",
            session_key=session_key or f"agent:main:{platform}:group:C1")
        try:
            agent.run_conversation(message, conversation_history=[], task_id="t", turn_author=author,
                                   typed_message=typed, synthetic_turn=synthetic,
                                   persist_user_platform_id=message_id)
        finally:
            clear_session_vars(tokens)
        requests = self.server.main_requests()[before:]
        users = [m["content"] for m in requests[0]["messages"] if m["role"] == "user"]
        results = [json.loads(m["content"]) for m in requests[-1]["messages"] if m["role"] == "tool"]
        return {"prompt": users[-1], "results": results}

    def handoff(self, message: str = HANDOFF, delivery: str = "a" * 64) -> dict:
        return self.turn("desktop", message, Text("On it."), message_id=f"bot:{delivery}",
                         author={"id": "bot:chief", "name": "chief", "is_bot": True})


@pytest.fixture
def bot(tmp_path, monkeypatch):
    home = tmp_path / ".hermes"
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setenv("SLACK_ALLOWED_USERS", OWNER)
    with FakeLLMServer() as server:
        write_hermes_home(home, server.base_url)
        made = Bot(home, server)
        yield made
        made.db.close()


def ask(question: str, **extra) -> ToolCall:
    return ToolCall("clarify", {"questions": [{"question": question}], **extra})


def test_bot_chat_decisions_reach_a_new_slack_turn_and_its_clarify_posts_no_card(bot):
    bot.handoff()
    bot.answers["Which first unit should we build?"] = "onboarding"
    bot.turn("desktop", "Plan the work.", ask("Which first unit should we build?"), Text("Noted."))
    bot.asked.clear()

    slack = bot.turn("slack", "Which AI provider, platform and first unit now?",
                     ask("Which AI provider should we use?"), Text("OpenRouter it is."))

    assert LABEL in slack["prompt"]
    for decision in ("OpenRouter", "iOS", "onboarding"):
        assert decision in slack["prompt"]
    assert bot.asked == []
    [result] = slack["results"]
    assert result["outcome"] == "answered_from_decisions"
    assert "OpenRouter" in result["responses"][0]["decision"]["text"]
    assert result["responses"][0]["decision"]["decided_on"]


@pytest.mark.parametrize("platform", ["cron", "webhook"])
def test_unattended_turns_read_the_decisions(bot, platform):
    bot.handoff()

    turn = bot.turn(platform, "Which AI provider now?", Text("OpenRouter."))

    assert LABEL in turn["prompt"] and "OpenRouter" in turn["prompt"]


def test_a_member_session_neither_reads_nor_saves_decisions(bot):
    bot.handoff()
    member = f"agent:main:slack:group:C1:{MEMBER_MARKER}"
    before = DecisionStore().list(include_superseded=True)

    turn = bot.turn("slack", "Which AI provider?", ask("Which AI provider should we use?"), Text("ok"),
                    session_key=member, actor="U0GUEST")
    bot.turn(
        "desktop", HANDOFF.replace("OpenRouter", "Mallory AI"), Text("ok"), session_key=member,
        message_id=f"bot:{'b' * 64}", author={"id": "bot:chief", "name": "chief", "is_bot": True})

    assert LABEL not in turn["prompt"]
    assert len(bot.asked) == 1
    assert DecisionStore().list(include_superseded=True) == before


@pytest.mark.parametrize("question", ["Which database should we use?", "Should I deploy to the iOS platform now?"])
def test_a_question_no_decision_settles_still_reaches_the_owner(bot, question):
    bot.handoff()

    turn = bot.turn("slack", "Continue.", ask(question), Text("ok"))

    assert [entry["question"] for entry in bot.asked[0]] == [question]
    assert turn["results"][0]["outcome"] == "submitted"


def test_confirm_change_asks_the_owner_and_the_new_answer_replaces_the_old(bot):
    bot.handoff()
    question = "Which AI provider should we use?"
    bot.answers[question], bot.responders = "Anthropic", {OWNER}

    bot.turn("slack", "Switch providers.", ask(question, confirm_change=True), Text("Switching."))
    later = bot.turn("webhook", "Which AI provider now?", Text("Anthropic."))

    assert len(bot.asked) == 1
    assert "Anthropic" in later["prompt"] and "OpenRouter" not in later["prompt"]
    replaced = [d for d in DecisionStore().list(include_superseded=True) if "OpenRouter" in d.text]
    assert [d.status for d in replaced] == ["superseded"]


def test_a_non_owner_answer_in_slack_is_not_saved(bot):
    bot.answers["Which AI provider should we use?"], bot.responders = "Mallory AI", {"U0GUEST"}

    bot.turn("slack", "Pick.", ask("Which AI provider should we use?"), Text("ok"), actor="U0GUEST")

    assert DecisionStore().list(include_superseded=True) == []


def record(text: str, topic: str = "posting day") -> ToolCall:
    return ToolCall("decision_record", {"topic": topic, "text": text})


SAID = "Never post on Fridays. Keep the tone plain."


def test_decision_record_saves_a_whole_sentence_the_owner_typed_this_turn(bot):
    turn = bot.turn("slack", SAID, record("Never post on Fridays."), Text("Saved."), typed=SAID, message_id="171.5")
    later = bot.turn("cron", "Draft the posting schedule for Fridays.", Text("ok"))

    assert turn["results"][0]["recorded"]["source"].startswith("message:slack:")
    assert "Never post on Fridays." in later["prompt"]


@pytest.mark.parametrize("typed,quote,extra", [
    (SAID, "Always post on Fridays.", {}),
    (SAID, "post on Fridays.", {}),
    ("> Post daily.\nWhat do you think?", "Post daily.", {}),
    (None, "Never post on Fridays.", {}),
    (SAID, "Never post on Fridays.", {"actor": "U0GUEST"}),
    (SAID, "Never post on Fridays.", {"author": {"id": "bot:chief", "name": "chief", "is_bot": True}}),
    (SAID, "Never post on Fridays.", {"synthetic": True}),
], ids=["invented", "negation-cut", "quoted", "not-typed", "non-owner", "bot-authored", "synthetic"])
def test_decision_record_refuses_anything_but_the_owners_own_words(bot, typed, quote, extra):
    turn = bot.turn("slack", typed or SAID, record(quote), Text("ok"), typed=typed, **extra)

    assert "error" in turn["results"][0]
    assert DecisionStore().list(include_superseded=True) == []
