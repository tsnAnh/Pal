"""The host's Claude Code login: format check, ``claude auth status`` probe, host-wide publish.

The token lives in the launch home's ``.env`` as ``CLAUDE_CODE_OAUTH_TOKEN`` and in this process's
``os.environ``, which every ``claude`` child inherits. It is never returned, logged or put on a command line.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
from dataclasses import dataclass

from tui_gateway.contracts.claude_login import ClaudeLoginStatus

ENV_KEY = "CLAUDE_CODE_OAUTH_TOKEN"
TOKEN_PREFIX = "sk-ant-oat01-"
MIN_LENGTH, MAX_LENGTH = 40, 400
PROBE_TIMEOUT_SECONDS = 20
TOKEN_PROBE_TIMEOUT_SECONDS = 90
TOKEN_PROBE_ARGS = ("-p", "Reply with OK", "--max-turns", "1", "--output-format", "json", "--model", "haiku",
                    "--strict-mcp-config")
TOKEN_PROBE_ENV = {"DISABLE_AUTOUPDATER": "1", "DISABLE_TELEMETRY": "1", "DISABLE_ERROR_REPORTING": "1"}
REJECTED_STATUSES = (401, 403)
_BODY = re.compile(r"[A-Za-z0-9_-]+")


class TokenFormatError(ValueError):
    pass


class CliMissingError(RuntimeError):
    pass


class ProbeError(RuntimeError):
    pass


@dataclass(frozen=True)
class Probe:
    logged_in: bool
    plan: str


def normalize_token(raw: object) -> str:
    token = raw.strip() if isinstance(raw, str) else ""
    body = token[len(TOKEN_PREFIX):]
    if (not token.startswith(TOKEN_PREFIX) or not MIN_LENGTH <= len(token) <= MAX_LENGTH
            or not _BODY.fullmatch(body)):
        raise TokenFormatError("That doesn't look like a Claude token. Run `claude setup-token` and paste the "
                               "whole token it prints.")
    return token


def claude_executable() -> str | None:
    from agent.anthropic_adapter import find_claude_code_cli
    return find_claude_code_cli("claude")


def _child_env(token: str | None = None) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("ANTHROPIC_")}
    if token is not None:
        env[ENV_KEY] = token
    return env


def _run_json(argv: list[str], env: dict[str, str], timeout: int, cwd: str | None = None) -> dict:
    try:
        done = subprocess.run(argv, env=env, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=timeout, check=False)
        data = json.loads(done.stdout)
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        raise ProbeError(type(exc).__name__) from None
    if not isinstance(data, dict):
        raise ProbeError("unexpected output")
    return data


def _auth_status(executable: str, env: dict[str, str]) -> Probe:
    data = _run_json([executable, "auth", "status"], env, PROBE_TIMEOUT_SECONDS)
    return Probe(logged_in=data.get("loggedIn") is True, plan=str(data.get("subscriptionType") or "").strip())


def _token_works(executable: str, token: str) -> bool:
    with tempfile.TemporaryDirectory(prefix="hermes-claude-probe-") as scratch:
        env = {**_child_env(token), "CLAUDE_CONFIG_DIR": scratch, **TOKEN_PROBE_ENV}
        data = _run_json([executable, *TOKEN_PROBE_ARGS], env, TOKEN_PROBE_TIMEOUT_SECONDS, cwd=scratch)
    if data.get("is_error") is False:
        return True
    if data.get("api_error_status") in REJECTED_STATUSES:
        return False
    raise ProbeError("token check did not finish")


def verify_token(token: str) -> Probe:
    executable = claude_executable()
    if executable is None:
        raise CliMissingError
    return Probe(logged_in=_token_works(executable, token), plan="")


def current_status() -> ClaudeLoginStatus:
    executable = claude_executable()
    if executable is None:
        return ClaudeLoginStatus(logged_in=False, plan="", source="none", cli_available=False)
    token = os.environ.get(ENV_KEY, "").strip()
    if token:
        return ClaudeLoginStatus(logged_in=_token_works(executable, token), plan="", source="token",
                                 cli_available=True)
    probe = _auth_status(executable, _child_env())
    return ClaudeLoginStatus(logged_in=probe.logged_in, plan=probe.plan, source="cli" if probe.logged_in else "none",
                             cli_available=True)


def accepted_status(probe: Probe) -> ClaudeLoginStatus:
    return ClaudeLoginStatus(logged_in=True, plan=probe.plan, source="token", cli_available=True)


def store_token(token: str) -> None:
    from hermes_cli.config import require_env_writable, save_env_value
    require_env_writable(ENV_KEY, "set")
    save_env_value(ENV_KEY, token)
    os.environ[ENV_KEY] = token


def clear_token() -> None:
    from hermes_cli.config import remove_env_value, require_env_writable
    require_env_writable(ENV_KEY, "remove")
    remove_env_value(ENV_KEY)
    os.environ.pop(ENV_KEY, None)
