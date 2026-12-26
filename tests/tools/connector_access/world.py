from __future__ import annotations

import asyncio
import json
import os
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import hermes_yaml as yaml

from tools.connector_access import record, requests
from tools.connector_access.record import BotAccess
from tools.mcp_tool_rpc_gate import InFlightCalls, RpcGate

GITHUB = {"url": "https://api.githubcopilot.com/mcp/"}
LINEAR = {"url": "https://mcp.linear.app/mcp", "auth": "oauth"}
TOOL = "mcp_github_list_issues"


class Install:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.bot = root / "profiles" / "helper"
        self.other = root / "profiles" / "writer"

    def servers(self, home: Path, servers: dict) -> None:
        home.mkdir(parents=True, exist_ok=True)
        (home / "config.yaml").write_text(yaml.safe_dump({"model": {}, "mcp_servers": servers}))

    def sign_in(self, server: str, home: Path) -> None:
        from mcp.shared.auth import OAuthToken

        from tools.mcp.auth.storage import HermesTokenStorage

        token = OAuthToken(access_token="made-up", token_type="Bearer", expires_in=3600)
        asyncio.run(HermesTokenStorage(server, hermes_home=home).set_tokens(token))

    def permissions(self, **bots: BotAccess) -> None:
        with record.exclusive():
            record.write(bots)
        record.marker_path().touch()

    def waiting(self, home: Path | None = None) -> list[requests.Request]:
        return requests.pending(home or self.bot)

    @contextmanager
    def acting_as(self, home: Path):
        previous = os.environ["HERMES_HOME"]
        os.environ["HERMES_HOME"] = str(home)
        try:
            yield
        finally:
            os.environ["HERMES_HOME"] = previous


def install(tmp_path: Path, monkeypatch) -> Install:
    root = tmp_path / ".hermes"
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setenv("HERMES_HOME", str(root))
    made = Install(root)
    made.servers(root, {"github": GITHUB})
    for home in (made.bot, made.other):
        made.servers(home, {})
    return made


def fake_session() -> MagicMock:
    session = MagicMock()
    session.call_tool = AsyncMock(return_value=SimpleNamespace(
        content=[SimpleNamespace(type="text", text="three open issues")], isError=False, structuredContent=None))
    return session


def run_on_loop(coro_or_factory, timeout=30):
    from tools.mcp.models import get_runtime_store

    async def run():
        for server in list(get_runtime_store().servers.values()):
            server._rpc_lock, server._inflight_calls = RpcGate(), InFlightCalls()
        return await (coro_or_factory() if callable(coro_or_factory) else coro_or_factory)

    return asyncio.run(run())


def parsed(result: str) -> dict:
    return json.loads(result)
