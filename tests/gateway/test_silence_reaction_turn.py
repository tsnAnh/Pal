"""A real provider-scripted turn that answers ``[SILENT] 👍`` in a direct message: the user's message is
reacted to, nothing is sent, and the unexpected-silence notice never appears."""
from unittest.mock import MagicMock

import pytest

import run_agent
from gateway.config import Platform
from gateway.platforms.event import MessageEvent
from gateway.session import SessionSource
from persistence_assembly import open_persistence, profile_scope
from tests.agent import test_empty_response_recovery_persistence as recovery
from tests.gateway.test_gateway_silence_tokens import _runner
from tests.gateway.test_run_progress_topics import ProgressCaptureAdapter

real_loop = recovery.real_loop
WARNING = "The model returned only a silence marker"


class ReactingAdapter(ProgressCaptureAdapter):
    def __init__(self, platform, *, reaction_works=True):
        super().__init__(platform=platform)
        self.reactions = []
        self.reaction_works = reaction_works

    async def react_to_message(self, event, emoji):
        self.reactions.append((event.message_id, emoji))
        return self.reaction_works


async def _turn(monkeypatch, tmp_path, loop, final_text, *, reaction_works, platform=Platform.TELEGRAM):
    agent = loop.agent
    script = [recovery._response(final_text)]
    agent.client = MagicMock()
    agent.client.chat.completions.create.side_effect = lambda **_kw: script.pop(0)

    class IsolatedAgent(run_agent.AIAgent):
        def __new__(cls, **kwargs):
            for key, value in kwargs.items():
                if key.endswith("callback"):
                    setattr(agent, key, value)
            return agent

    monkeypatch.setattr(run_agent, "AIAgent", IsolatedAgent)
    adapter = ReactingAdapter(platform, reaction_works=reaction_works)
    runner = _runner(monkeypatch, tmp_path)
    runner.adapters = {platform: adapter}
    runner.session_store.get_model_override.return_value = None
    source = SessionSource(platform=platform, chat_id="dm-react", chat_type="dm", user_id="human")
    key = f"agent:main:{platform.value}:dm:dm-react"
    entry = runner.session_store.get_or_create_session.return_value
    entry.session_key, entry.session_id, entry.platform, entry.chat_type = key, loop.sid, platform, "dm"
    event = MessageEvent(text="thanks, that fixed it", source=source, message_id="31", reply_expected=True)
    reply = await runner._handle_message_with_agent(event, source, key, 1)
    assert not script, "the real agent must consume the scripted provider sequence"
    return adapter, event, reply


@pytest.mark.asyncio
async def test_the_user_message_gets_the_reaction_and_no_text(monkeypatch, tmp_path, real_loop):
    adapter, event, reply = await _turn(monkeypatch, tmp_path, real_loop, "[SILENT] 👍", reaction_works=True)
    assert adapter.reactions == [("31", "👍")]
    assert adapter.sent == [] and not reply
    assert event._answered_with_reaction is True


@pytest.mark.asyncio
async def test_a_reaction_that_cannot_be_sent_leaves_the_chat_silent(monkeypatch, tmp_path, real_loop):
    adapter, event, reply = await _turn(monkeypatch, tmp_path, real_loop, "[SILENT] 👍", reaction_works=False)
    assert adapter.reactions == [("31", "👍")]
    assert adapter.sent == [] and not reply
    assert WARNING not in str(adapter.sent) + (reply or "")
    assert getattr(event, "_answered_with_reaction", False) is False


@pytest.mark.asyncio
async def test_a_bare_marker_still_gets_the_visible_notice_and_no_reaction(monkeypatch, tmp_path, real_loop):
    adapter, _event, reply = await _turn(monkeypatch, tmp_path, real_loop, "[SILENT]", reaction_works=True)
    assert adapter.reactions == []
    assert WARNING in (reply or "") + str(adapter.sent)


@pytest.mark.asyncio
async def test_a_pal_chat_stores_the_reaction_on_the_owners_message_and_shows_no_bubble(monkeypatch, tmp_path, real_loop):
    from gateway.session_timeline import load_timeline
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    adapter, _event, reply = await _turn(
        monkeypatch, tmp_path, real_loop, "[SILENT] 👍", reaction_works=True, platform=Platform.LOCAL)
    assert adapter.sent == [] and not reply
    store = open_persistence(profile_scope(home=tmp_path))
    try:
        entries = list(load_timeline(str(tmp_path), store.messages, real_loop.sid, str(tmp_path)).entries)
    finally:
        store.close()
    assert [entry["role"] for entry in entries] == ["user"]
    assert entries[0]["text"] == "thanks, that fixed it"
    assert [(r["emoji"], r["author"]) for r in entries[0]["display_metadata"]["reactions"]] == [("👍", "agent")]
