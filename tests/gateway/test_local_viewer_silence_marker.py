"""A local viewer (Pal, TUI, Desktop) never sees a silence marker stream by.

Real ``GatewayRunner._run_agent`` on a ``LOCAL`` source with a real ``AIAgent`` and a loopback model. A
viewer keeps streamed text when ``message.complete`` is empty, so a marker sent as a delta stayed in the chat.
"""

import os
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from gateway.config import Platform, StreamingConfig
from gateway.session import SessionSource
from gateway.session_local import LocalSessionAdapter
from gateway.session_results import execution_result
from tests.fakes.fake_llm_provider import FakeLLMServer, Text, ToolCall
from tests.fakes.redactor_plugin import redactor_home
from tests.gateway.test_run_progress_topics import _make_runner


async def _streamed(monkeypatch, *responses):
    import gateway.run as gateway_run
    from hermes_cli import plugins

    home = Path(os.environ["HERMES_HOME"])
    authority = MagicMock()
    authority.sessions = {"sid": MagicMock()}
    authority.persistence.aio.admissions.list = AsyncMock(return_value=[])
    authority.db.get_session.return_value = {"runtime_generation": 1}
    authority.publish_execution.return_value = True
    source = SessionSource(platform=Platform.LOCAL, chat_id="sid", user_id="u", chat_type="dm")
    with FakeLLMServer(list(responses)) as srv:
        redactor_home(home, srv.base_url, hold=False)
        plugins._reset_plugin_managers_for_tests()
        monkeypatch.setattr(gateway_run, "_hermes_home", home)
        monkeypatch.setattr(gateway_run, "_resolve_runtime_agent_kwargs", lambda: {
            "api_key": "sk-fake-e2e", "base_url": srv.base_url, "provider": "custom", "api_mode": "chat_completions"})
        runner = _make_runner(LocalSessionAdapter(authority))
        runner.session_authority = authority
        runner.config.streaming = StreamingConfig(enabled=True, edit_interval=0.01, buffer_threshold=1, cursor="")
        token = execution_result.set({})
        try:
            await runner._run_agent(message="hi", context_prompt="", history=[], source=source, session_id="sid",
                                    session_key="agent:main:local:sid")
        finally:
            execution_result.reset(token)
            plugins._reset_plugin_managers_for_tests()
    frames = [(c.args[2], c.args[3]) for c in authority.publish_execution.call_args_list]
    return "".join(payload.get("text") or "" for kind, payload in frames
                   if kind == "message.delta" or (kind == "message.interim" and not payload.get("already_streamed")))


@pytest.mark.asyncio
@pytest.mark.parametrize("reply, shown", [
    ("[SILENT] 👍", ""),
    ("[SILENT]", ""),
    ("It is booked.\n\n[SILENT]", "It is booked."),
    ("It is booked.\n\nNO", "It is booked.\n\nNO"),
    ("NO problem at all", "NO problem at all"),
])
async def test_a_viewer_sees_the_reply_and_never_the_marker(monkeypatch, reply, shown):
    assert (await _streamed(monkeypatch, Text(reply, chunk_chars=3))).strip() == shown


@pytest.mark.asyncio
async def test_a_held_line_before_a_tool_call_is_released_there(monkeypatch):
    streamed = await _streamed(monkeypatch, ToolCall("todo_list", {}, text="No"), Text("Done now.", chunk_chars=3))
    assert streamed.split() == ["No", "Done", "now."]
