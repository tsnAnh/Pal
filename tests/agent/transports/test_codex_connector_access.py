from __future__ import annotations

import tomllib

import pytest

from agent.transports.codex_connector_access import disabled_server_args
from tests.tools.connector_access.world import install
from tools.connector_access import BotAccess, record

NAMES = ("github", "github@work", "linear", "linear@home", "house kit.v2", "personal")


@pytest.fixture
def codex(tmp_path, monkeypatch):
    made = install(tmp_path, monkeypatch)
    made.servers(made.root, {"house kit.v2": {"url": "https://house.example/mcp"}})
    made.permissions(helper=BotAccess(allowed=frozenset({"linear"})))
    made.codex = tmp_path / "codex"
    made.codex.mkdir()
    (made.codex / "config.toml").write_text("".join(
        f'[mcp_servers."{name}"]\nurl = "https://one.example/mcp"\n' for name in NAMES))
    return made


def turned_off(codex) -> set[str]:
    with codex.acting_as(codex.bot):
        flag, override = disabled_server_args(str(codex.codex))
    assert flag == "-c"
    key, _, value = override.partition("=")
    assert key == "mcp_servers", "codex splits an override's key on dots and refuses quotes in it"
    servers = tomllib.loads(f"value = {value}")["value"]
    assert all(server == {"enabled": False} for server in servers.values())
    return set(servers)


def test_codex_starts_only_the_servers_the_owner_allowed_whatever_their_name(codex):
    assert turned_off(codex) == {"github", "github@work", "house kit.v2"}


def test_an_unreadable_record_keeps_every_shared_server_off(codex):
    record.record_path().write_text("{")
    assert turned_off(codex) == set(NAMES) - {"personal"}


def test_nothing_is_passed_when_every_server_is_allowed(codex):
    codex.permissions(helper=BotAccess(all_apps=True))
    with codex.acting_as(codex.bot):
        assert disabled_server_args(str(codex.codex)) == []
