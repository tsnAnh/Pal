from __future__ import annotations

import threading
import types
from pathlib import Path

import pytest

from tests.replay.server_cases import cases, red
from tui_gateway import server as srv


class _InlineTurnThread(threading.Thread):
    def start(self):
        if (self.name or "").startswith("prompt-"):
            self.run()
        else:
            super().start()


@pytest.fixture
def turn_env(monkeypatch, tmp_path):
    monkeypatch.setattr(threading, "Thread", _InlineTurnThread)
    for name in ("_emit", "_wire_callbacks", "_sync_agent_model_with_config", "_register_session_cwd",
                 "_sync_session_key_after_compress", "_interrupt_busy_session"):
        monkeypatch.setattr(srv, name, lambda *a, **k: None, raising=False)
    monkeypatch.setattr(srv, "_session_cwd", lambda session: str(tmp_path))
    monkeypatch.setattr(srv, "_get_usage", lambda agent: {})


def _session(agent) -> dict:
    return {
        "agent": agent, "session_key": "gw-session-key", "history": [], "history_lock": threading.Lock(),
        "history_version": 0, "running": False, "attached_images": [], "image_counter": 0, "cols": 80,
        "slash_worker": None, "show_reasoning": False, "tool_progress_mode": "all", "inflight_turn": None,
        "transport": None,
    }


@pytest.mark.parametrize("case", cases("typed-vs-stored"))
def test_what_the_person_typed_is_what_the_server_stores(case, tmp_path: Path, turn_env):
    for name, body in case["files"].items():
        (tmp_path / name).write_text(body, encoding="utf-8")
    seen: list[dict] = []

    def run_conversation(user_message, *, persist_user_message=None, **kwargs):
        seen.append({"stored": persist_user_message})
        return {"final_response": "ok"}

    agent = types.SimpleNamespace(session_id="a", run_conversation=run_conversation, clear_interrupt=lambda: None,
                                  interrupt=lambda: None)
    srv._run_prompt_submit("r", "sid", _session(agent), case["typed"])
    assert seen, "the turn never reached the agent"
    if seen[0]["stored"] != case["typed"]:
        red(case, f"typed {len(case['typed'])} characters, the stored row would hold {len(str(seen[0]['stored']))}")
