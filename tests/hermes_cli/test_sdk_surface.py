"""SDK surface declarations through actual discovery."""

import os

import pytest

from agent import redact
from hermes_cli import plugins
from hermes_cli.plugins_session_env import resolve_session_env
from tests.hermes_cli.plugin_host_support import _home_with_plugins


_PACKAGE = """
import os
from hermes_sdk import Plugin
from hermes_sdk.surface import ApprovalRequest, PromptSession

plugin = Plugin()
group = Plugin()

async def present(request: ApprovalRequest):
    raise AssertionError('Hermes shows its own prompts')

def section(info: PromptSession):
    return f'{info.session_id}/{info.client}@{os.getpid()}'

def env(session_id):
    return {'PANEL': f'{session_id}@{os.getpid()}', 'OTHER': 'not declared'}

group.approval_transport('panel', present)
group.session_env(['PANEL'], env)
group.system_prompt_section('intro', ' Welcome ')
group.system_prompt_section('session', section, max_chars=30)
group.redaction_patterns([r'panel-[a-z]{20}', '.*'])
plugin.include(group)
"""

_TOKEN = "panel-abcdefghijklmnopqrst"


@pytest.fixture(params=["in_process", "host"])
def installed(request, tmp_path, monkeypatch):
    _home_with_plugins(tmp_path, monkeypatch, {"panel": _PACKAGE}, request.param)
    monkeypatch.setenv("HERMES_BUNDLED_PLUGINS", str(tmp_path / "bundled"))
    assert redact.redact_sensitive_text(_TOKEN, force=True) == _TOKEN
    manager = plugins.get_plugin_manager()
    try:
        plugins.discover_plugins(force=True)
        assert not manager.failed_loads()
        pid = manager._plugin_host().info["pid"] if request.param == "host" else os.getpid()
        assert pid and (pid != os.getpid()) == (request.param == "host")
        yield manager, pid
    finally:
        manager.unload()
        if host := manager._running_plugin_host():
            host.shutdown()
        redact._reset_plugin_redaction_patterns()


def test_session_outputs_and_additive_redaction(installed):
    manager, pid = installed
    facts = {"session_id": "s", "client": "terminal", "extra": object()}
    assert [s.content for s in manager.render_system_prompt_sections(facts)] == [
        "Welcome",
        f"s/terminal@{pid}",
    ]
    assert resolve_session_env("s") == {"PANEL": f"s@{pid}"}
    oversize = manager.render_system_prompt_sections({**facts, "client": "x" * 31})
    assert oversize[0].content == "Welcome" and "is not shown" in oversize[1].content
    builtin = "sk-proj-" + "x" * 32
    manager.unload("panel")
    assert manager.render_system_prompt_sections(facts) == []
    assert resolve_session_env("s") == {}
    masked = redact.redact_sensitive_text(f"plain {_TOKEN} {builtin}", force=True)
    assert (
        masked.startswith("plain ") and _TOKEN not in masked and builtin not in masked
    )


def test_host_still_refuses_raw_transport(tmp_path, monkeypatch):
    raw = "def register(ctx): ctx.register_approval_transport('raw', lambda r: r.respond('once'))"
    _home_with_plugins(tmp_path, monkeypatch, {"raw": raw}, "host")
    monkeypatch.setenv("HERMES_BUNDLED_PLUGINS", str(tmp_path / "bundled"))
    manager = plugins.get_plugin_manager()
    try:
        plugins.discover_plugins(force=True)
        assert "register_approval_transport" in str(manager.failed_loads())
    finally:
        manager.unload()
        if host := manager._running_plugin_host():
            host.shutdown()