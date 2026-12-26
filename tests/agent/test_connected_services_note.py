"""What the owner connects in the app reaches the model on the next turn, once per change, without moving the
system prompt bytes, and never in a chat with somebody else."""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from agent.connected_services_note import _NOTE_PREFIX
from gateway import oauth_client_setup as setup
from gateway.session_context import clear_session_vars, set_session_vars
from hermes_state import SessionDB
from run_agent import AIAgent

SESSION = "connected-services-session"
CONNECTED, EXPIRED = setup.ConnectionStatus.connected, setup.ConnectionStatus.needs_reconnect


@pytest.fixture
def home(tmp_path, monkeypatch):
    home = tmp_path / "hermes_home"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    return home


def _google(home, status):
    store = setup.OAuthClientStore(home)
    store.save_client(setup.ClientRecord(setup.GOOGLE_PROVIDER, setup.profile_key(home), "id-item", "secret-item"))
    if status is None:
        store.delete_connection(setup.GOOGLE_PROVIDER, setup.profile_key(home))
    else:
        store.set_connection(setup.GOOGLE_PROVIDER, setup.profile_key(home), status, None)


def _agent(db):
    with (patch("model_tools.get_tool_definitions", return_value=[]),
          patch("model_tools.check_toolset_requirements", return_value={}),
          patch("agent.process_bootstrap.OpenAI")):
        agent = AIAgent(api_key="test-key-1234567890", base_url="https://openrouter.ai/api/v1", quiet_mode=True,
                        skip_context_files=True, skip_memory=True, session_db=db, session_id=SESSION,
                        platform="desktop")
    agent.client = MagicMock()
    agent.client.chat.completions.create.side_effect = lambda **_kw: SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content="ok", tool_calls=None), finish_reason="stop")],
        model="test/model", usage=SimpleNamespace(prompt_tokens=5, completion_tokens=2, total_tokens=7))
    return agent


def _turns(home, states, *, warm):
    db = SessionDB(db_path=home / "state.db")
    sent, agent, history = [], None, None
    for index, state in enumerate(states):
        _google(home, state)
        if agent is None or not warm:
            agent = _agent(db)
            history = db.get_messages_as_conversation(SESSION)
        history = agent.run_conversation(f"turn {index}", conversation_history=history or None)["messages"]
        messages = agent.client.chat.completions.create.call_args.kwargs["messages"]
        content = messages[-1]["content"]
        sent.append((messages[0]["content"], content.partition(_NOTE_PREFIX)[2]))
    return sent


@pytest.mark.parametrize("warm", [False, True], ids=["fresh-agent-per-turn", "warm-agent"])
def test_each_change_is_told_once_and_the_system_prompt_never_moves(home, warm):
    sent = _turns(home, [None, CONNECTED, CONNECTED, EXPIRED, EXPIRED, None, None, CONNECTED], warm=warm)
    notes = [note for _system, note in sent]
    assert [bool(note) for note in notes] == [False, True, False, True, False, True, False, True]
    assert notes[1].startswith("Google Workspace (google-workspace). ")
    assert notes[3].startswith("none. Needs a new sign-in by the user: Google Workspace (google-workspace). ")
    assert notes[5].startswith("none. ") and "google-workspace" not in notes[5]
    assert len({system for system, _note in sent}) == 1


def test_another_person_in_a_chat_never_learns_what_the_owner_connected(home):
    tokens = set_session_vars(platform="telegram", chat_id="c1", user_id="stranger", actor_id="stranger")
    try:
        assert [note for _system, note in _turns(home, [CONNECTED], warm=True)] == [""]
    finally:
        clear_session_vars(tokens)


def test_an_unreadable_connection_record_never_stops_the_turn(home):
    (home / setup.DB_NAME).mkdir()
    with patch(f"{__name__}._google"):
        assert [note for _system, note in _turns(home, [None], warm=True)] == [""]


def test_a_bot_that_can_ask_the_owner_learns_what_it_may_ask_for(home):
    db = SessionDB(db_path=home / "state.db")
    agent = _agent(db)
    agent.enabled_toolsets = ["secure_form"]
    sent = []
    history = None
    for turn in ("hello", "again"):
        history = agent.run_conversation(turn, conversation_history=history)["messages"]
        sent.append(agent.client.chat.completions.create.call_args.kwargs["messages"][-1]["content"])
    assert "Not connected: " in sent[0] and "(linear)" in sent[0] and "kind permission" in sent[0]
    assert sent[1] == "again"
