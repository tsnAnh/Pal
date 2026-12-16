"""claude_login.status / set_token / clear: owner-only, a token is saved only after Claude Code accepts it, it is
kept in the launch home for every profile, and no answer or log ever carries it."""

from __future__ import annotations

import logging
import os
import stat
import types
import uuid
from pathlib import Path

import pytest

from hermes_cli.profiles import create_profile, get_profile_dir
from tui_gateway import server
from tui_gateway.contracts import METHODS
from tui_gateway.ws_legacy_fallback import _connection_profile_home, legacy_fallback_allowed

KEY = "CLAUDE_CODE_OAUTH_TOKEN"
NAMES = {"claude_login.status", "claude_login.set_token", "claude_login.clear"}

FAKE_CLAUDE = """#!/bin/sh
[ -z "$ANTHROPIC_API_KEY" ] || { echo '{"loggedIn": false}'; exit 1; }
if [ "$1" = "-p" ]; then
  case "$CLAUDE_CONFIG_DIR" in */hermes-claude-probe-*) ;; *) exit 3 ;; esac
  [ -n "$CLAUDE_CODE_OAUTH_TOKEN" ] && [ "$CLAUDE_CODE_OAUTH_TOKEN" = "$FAKE_CLAUDE_ACCEPTS" ] && {
    echo '{"type": "result", "is_error": false, "result": "OK"}'; exit 0; }
  echo '{"type": "result", "is_error": true, "api_error_status": 401, "result": "Failed to authenticate."}'; exit 1
fi
[ "$1 $2" = "auth status" ] || exit 2
[ -n "$CLAUDE_CODE_OAUTH_TOKEN" ] && { echo '{"loggedIn": true, "authMethod": "oauth_token"}'; exit 0; }
[ -n "$FAKE_CLAUDE_OWN_LOGIN" ] && { echo '{"loggedIn": true, "subscriptionType": "pro"}'; exit 0; }
echo '{"loggedIn": false}'; exit 1
"""


def _token() -> str:
    return "sk-ant-oat01-" + uuid.uuid4().hex + uuid.uuid4().hex[:12]


@pytest.fixture
def host(tmp_path, monkeypatch) -> Path:
    home = tmp_path / ".hermes"
    home.mkdir()
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setattr(server, "_hermes_home", home)
    for name in ("ANTHROPIC_API_KEY", "FAKE_CLAUDE_ACCEPTS", "FAKE_CLAUDE_OWN_LOGIN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv(KEY, "placeholder")
    monkeypatch.delenv(KEY)
    create_profile("scout", no_alias=True, no_skills=True)
    return home


@pytest.fixture
def fake_claude(host, tmp_path, monkeypatch) -> Path:
    bin_dir = tmp_path / "fakebin"
    bin_dir.mkdir()
    script = bin_dir / "claude"
    script.write_text(FAKE_CLAUDE)
    script.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}/usr/bin{os.pathsep}/bin")
    return script


def _call(method: str, params: dict | None = None) -> dict:
    return server.handle_request({"id": "1", "method": method, "params": params or {}})


def _result(method: str, params: dict | None = None) -> dict:
    response = _call(method, params)
    assert "error" not in response, response.get("error")
    return METHODS[method].result.model_validate(response["result"]).model_dump(mode="json")


def _env_file(home: Path) -> dict[str, str]:
    path = home / ".env"
    return dict(line.split("=", 1) for line in path.read_text().splitlines() if "=" in line) if path.exists() else {}


def test_bot_ticket_connection_is_refused_everywhere(host, fake_claude, monkeypatch):
    token = _token()
    monkeypatch.setenv("FAKE_CLAUDE_ACCEPTS", token)
    marker = _connection_profile_home.set("/some/profiles/bee")
    try:
        assert _call("claude_login.status")["error"]["code"] == 4403
        assert _call("claude_login.set_token", {"token": token})["error"]["code"] == 4403
        assert _call("claude_login.clear")["error"]["code"] == 4403
    finally:
        _connection_profile_home.reset(marker)
    assert _env_file(host) == {} and KEY not in os.environ


@pytest.mark.parametrize("bad", [
    "", "   ", "sk-ant-api03-" + "a" * 60, "sk-ant-oat01-short", "sk-ant-oat01-" + "a" * 400,
    "sk-ant-oat01-" + "a" * 30 + " " + "b" * 30, "sk-ant-oat01-" + "a" * 30 + "\n" + "b" * 30,
    "sk-ant-oat01-" + "a" * 30 + "=" * 10, "sk-ant-oat01-" + "é" * 40,
])
def test_a_malformed_token_is_refused_and_nothing_is_written(host, fake_claude, monkeypatch, bad):
    monkeypatch.setenv("FAKE_CLAUDE_ACCEPTS", bad.strip())
    response = _call("claude_login.set_token", {"token": bad})
    assert response["error"]["code"] == 4101
    assert _env_file(host) == {} and KEY not in os.environ


def test_a_token_claude_rejects_is_not_saved(host, fake_claude, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    token = _token()
    monkeypatch.setenv("FAKE_CLAUDE_ACCEPTS", _token())
    response = _call("claude_login.set_token", {"token": token})
    assert response["error"]["code"] == 4102
    assert "wasn't accepted" in response["error"]["message"]
    assert token not in repr(response) and token not in caplog.text
    assert _env_file(host) == {} and KEY not in os.environ


def test_claude_code_missing_is_its_own_error_and_saves_nothing(host, monkeypatch):
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    assert _result("claude_login.status") == {"logged_in": False, "plan": "", "source": "none", "cli_available": False}
    response = _call("claude_login.set_token", {"token": _token()})
    assert response["error"]["code"] == 4104
    assert _env_file(host) == {} and KEY not in os.environ


def test_an_accepted_token_is_kept_in_the_launch_home_even_when_the_connection_is_scoped_elsewhere(
        host, fake_claude, monkeypatch, caplog):
    from hermes_constants import reset_hermes_home_override, set_hermes_home_override
    caplog.set_level(logging.DEBUG)
    token = _token()
    monkeypatch.setenv("FAKE_CLAUDE_ACCEPTS", token)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "must-not-reach-claude")
    scout = get_profile_dir("scout")
    override = set_hermes_home_override(str(scout))
    try:
        answer = _result("claude_login.set_token", {"token": f"  {token}\n"})
    finally:
        reset_hermes_home_override(override)
    assert answer == {"logged_in": True, "plan": "", "source": "token", "cli_available": True}
    assert _env_file(host)[KEY] == token
    assert stat.S_IMODE((host / ".env").stat().st_mode) == 0o600
    assert KEY not in _env_file(scout)
    assert os.environ[KEY] == token
    assert token not in caplog.text


def test_the_token_reaches_the_process_env_while_the_host_serves_several_profiles(host, fake_claude, monkeypatch):
    from agent.secret_scope import reset_multiplex_context, set_multiplex_context
    token = _token()
    monkeypatch.setenv("FAKE_CLAUDE_ACCEPTS", token)
    context = set_multiplex_context(True)
    try:
        _result("claude_login.set_token", {"token": token})
    finally:
        reset_multiplex_context(context)
    assert os.environ[KEY] == token and _env_file(host)[KEY] == token


def test_clear_removes_the_token_and_reports_the_remaining_login(host, fake_claude, monkeypatch):
    token = _token()
    monkeypatch.setenv("FAKE_CLAUDE_ACCEPTS", token)
    _result("claude_login.set_token", {"token": token})
    monkeypatch.setenv("FAKE_CLAUDE_OWN_LOGIN", "1")
    answer = _result("claude_login.clear")
    assert KEY not in _env_file(host) and KEY not in os.environ
    assert answer == {"logged_in": True, "plan": "pro", "source": "cli", "cli_available": True}
    monkeypatch.delenv("FAKE_CLAUDE_OWN_LOGIN")
    assert _result("claude_login.clear")["logged_in"] is False


def test_status_names_the_source_and_never_carries_the_token(host, fake_claude, monkeypatch):
    assert _result("claude_login.status") == {"logged_in": False, "plan": "", "source": "none", "cli_available": True}
    token = _token()
    monkeypatch.setenv("FAKE_CLAUDE_ACCEPTS", token)
    monkeypatch.setenv(KEY, token)
    response = _call("claude_login.status")
    assert response["result"] == {"logged_in": True, "plan": "", "source": "token", "cli_available": True}
    assert token not in repr(response)


def test_a_saved_token_the_service_no_longer_accepts_reads_as_signed_out(host, fake_claude, monkeypatch):
    token = _token()
    monkeypatch.setenv(KEY, token)
    monkeypatch.setenv("FAKE_CLAUDE_ACCEPTS", _token())
    assert _result("claude_login.status") == {"logged_in": False, "plan": "", "source": "token", "cli_available": True}


def test_a_claude_that_cannot_be_asked_is_a_failure_not_a_signed_out_answer(host, fake_claude):
    fake_claude.write_text("#!/bin/sh\necho not-json\n")
    assert _call("claude_login.status")["error"]["code"] == 5103


def test_workers_and_capability_less_connections_cannot_reach_the_methods():
    from gateway.runtime_bootstrap import _PURPOSE_CAPABILITIES
    worker = types.SimpleNamespace(capabilities=frozenset({"worker:adopt"}))
    owner = types.SimpleNamespace(capabilities=frozenset(_PURPOSE_CAPABILITIES["interactive"]))
    for name in NAMES:
        assert not legacy_fallback_allowed(worker, name)
        assert not legacy_fallback_allowed(types.SimpleNamespace(capabilities=frozenset()), name)
        assert legacy_fallback_allowed(owner, name)


def test_the_token_shape_is_masked_in_logs():
    from agent.redact import redact_sensitive_text
    token = _token()
    assert token not in redact_sensitive_text(f"login failed for {token} today")
