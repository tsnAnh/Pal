"""An owner question raised on a held turn keeps its explanation; the rest of the turn stays held."""
import pytest

from gateway.reply_delivery import settle_local_reply
from persistence.conversation.sessions import NewSession
from persistence_assembly import open_persistence, profile_scope
from tests.fakes.fake_llm_provider import FakeLLMServer, Text, ToolCall, write_hermes_home
from tests.fixtures.storage_read import conversation

CONTEXT = "Option A keeps the review, option B dismisses it."
NARRATION = "Noting that on my list."


def _agent(store, **kwargs):
    from run_agent import AIAgent
    return AIAgent(api_key="sk-fake-e2e", provider="custom", model="fake-model", quiet_mode=True,
                   skip_context_files=True, skip_memory=True, session_id="asked", persistence=store, **kwargs)


def _stored(store):
    return {row["content"]: row for row in conversation(store, "asked") if row["role"] == "assistant"}


def test_a_bot_started_turn_shows_the_question_context_and_nothing_else(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    script = [ToolCall("clarify", {"question": "Dismiss the review?"}, text=CONTEXT),
              ToolCall("todo_list", {}, text=NARRATION), Text("[SILENT]")]
    with FakeLLMServer(script) as server:
        write_hermes_home(tmp_path, server.base_url)
        with open_persistence(profile_scope(home=tmp_path)) as store:
            agent = _agent(store, base_url=server.base_url, enabled_toolsets=["todo", "clarify"],
                           clarify_callback=lambda *args, **kwargs: "keep it")
            result = agent.run_conversation("Message from a bot [no reply needed]", hold_silence_reply=True,
                                            persist_user_display_kind="internal_notification")

            held = _stored(store)
            settle_local_reply(store, result, True, session_id="asked")
            settled = _stored(store)

    for rows in (held, settled):
        assert rows[CONTEXT].get("display_kind") is None, rows[CONTEXT]
        assert rows[NARRATION]["display_kind"] == "hidden"
        assert rows["[SILENT]"]["display_kind"] == "hidden"


@pytest.mark.parametrize("hold", ["_hold_silence_reply", "_mute_notification_reply"])
@pytest.mark.parametrize("tool, content, shown", [
    ("clarify", CONTEXT, True),
    ("manage_connections", CONTEXT, True),
    ("terminal", CONTEXT, False),
    ("clarify", "[SILENT]", False),
    ("clarify", f"{CONTEXT}\n[SILENT]", False),
])
def test_only_an_owner_question_without_a_silence_marker_escapes_a_hold(hold, tool, content, shown, tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    with open_persistence(profile_scope(home=tmp_path)) as store:
        store.sessions.create(NewSession(session_id="asked", source="cli"))
        agent = _agent(store, base_url="http://127.0.0.1:9/v1", enabled_toolsets=["todo"])
        setattr(agent, hold, True)
        agent._current_turn_id = "held-turn"
        row = {"role": "assistant", "content": content, "tool_calls": [
            {"id": "call", "type": "function", "function": {"name": tool, "arguments": "{}"}}]}

        agent._flush_messages_to_session_db([{"role": "user", "content": "wake"}, row])

        assert (conversation(store, "asked")[-1].get("display_kind") != "hidden") is shown


def test_manage_connections_context_reaches_the_person_under_interim_off():
    from agent.interim_delivery import InterimDelivery, InterimPolicy, stage_narration
    from run_agent import AIAgent

    agent = AIAgent.__new__(AIAgent)
    agent.interim_delivery = InterimDelivery(InterimPolicy.NONE, False)
    agent._hold_silence_reply = True
    shown = []
    agent.interim_assistant_callback = None
    agent.clarify_context_callback = lambda text, *, already_streamed=False: shown.append(text)
    row = {"role": "assistant", "content": CONTEXT, "tool_calls": [
        {"id": "c1", "type": "function", "function": {"name": "manage_connections", "arguments": "{}"}}]}

    stage_narration(agent, row)
    agent._emit_interim_assistant_message(row)

    assert shown == [CONTEXT]
    assert "display_kind" not in row
