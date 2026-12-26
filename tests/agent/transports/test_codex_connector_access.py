from __future__ import annotations

from agent.transports.codex_connector_access import disabled_server_args
from tests.tools.connector_access.world import install
from tools.connector_access import BotAccess, record


def test_codex_starts_with_only_the_apps_the_owner_allowed(tmp_path, monkeypatch):
    made = install(tmp_path, monkeypatch)
    made.permissions(helper=BotAccess(allowed=frozenset({"linear"})))
    codex = tmp_path / "codex"
    codex.mkdir()
    (codex / "config.toml").write_text("".join(
        f'[mcp_servers.{name}]\nurl = "https://{name}.example/mcp"\n' for name in ("github", "linear", "personal")))

    with made.acting_as(made.bot):
        assert disabled_server_args(str(codex)) == ["-c", "mcp_servers.github.enabled=false"]
        record.record_path().write_text("{")
        assert disabled_server_args(str(codex)) == [
            "-c", "mcp_servers.github.enabled=false", "-c", "mcp_servers.linear.enabled=false"]
