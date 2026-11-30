"""A decision the owner gave a bot on one surface is visible on every surface and checked before asking."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from gateway.session_context import clear_session_vars, set_session_vars
from persistence_assembly import open_persistence, profile_scope
from run_agent import AIAgent
from tests.fakes.fake_llm_provider import MODEL_ID, FakeLLMServer, Text, ToolCall, write_hermes_home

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

    def _clarify(self, questions):
        self.asked.append(questions)
        return {"answers": {q["qid"]: self.answers.get(q["question"], "yes") for q in questions},
                "outcome": "submitted"}

    def turn(self, platform: str, message: str, *script, author=None, session_key=None, actor=OWNER,
             typed=None, synthetic=False, message_id=None) -> dict:
        self.server.push(*script)
        before = len(self.server.main_requests())
        agent = AIAgent(
            api_key="sk-fake-e2e", base_url=self.server.base_url, provider="custom", model=MODEL_ID,
            enabled_toolsets=["clarify"], quiet_mode=True, skip_context_files=True, skip_memory=True,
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
