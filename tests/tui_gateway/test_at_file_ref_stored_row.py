from __future__ import annotations

import types

import pytest

from tests.tui_gateway.test_typed_message_origin import _session, turn_env
from tui_gateway import server as srv

pytestmark = pytest.mark.usefixtures("turn_env")

BODY = "SYNTHETIC-FILE-BODY-123"
REFERENCE = "summarize @file:notes.txt"


def _agent(seen):
    def run_conversation(user_message, *, persist_user_message=None, **kwargs):
        seen.append({"model_text": str(user_message), "persist": persist_user_message})
        return {"final_response": "ok"}

    return types.SimpleNamespace(session_id="a", run_conversation=run_conversation, clear_interrupt=lambda: None,
                                 interrupt=lambda: None)


def test_the_stored_user_message_keeps_the_reference_and_the_model_gets_the_content(tmp_path):
    (tmp_path / "notes.txt").write_text(BODY)
    seen = []
    srv._run_prompt_submit("r", "sid", _session(_agent(seen)), REFERENCE)
    assert BODY in seen[0]["model_text"]
    assert seen[0]["persist"] == REFERENCE


def test_a_missing_file_keeps_the_reference_and_tells_only_the_model():
    seen = []
    srv._run_prompt_submit("r", "sid", _session(_agent(seen)), REFERENCE)
    assert "not found" in seen[0]["model_text"]
    assert seen[0]["persist"] == REFERENCE
