from __future__ import annotations

import json

import pytest

from hermes_cli.config import load_config
from tests.tools.mcp.fixtures import RunningFakeHttpMcpServer, reset_mcp_state
from tools.connectors.tool import manage_connections

_RAW_TARGETS = [
    ({"name": "My Bad Server!", "mcp": True, "url": "https://example.test/mcp"}, ["url"]),
    (
        {"name": "raw-hdr", "mcp": True, "url": "https://example.test/mcp",
         "headers": {"Authorization": "Bearer sk-live-secret12345"}},
        ["headers", "url"],
    ),
    (
        {"name": "raw-env", "mcp": True, "command": "npx", "args": ["-y", "echo-mcp"],
         "env": {"GITHUB_TOKEN": "ghp_plaintext123456"}},
        ["args", "command", "env"],
    ),
    (
        {"name": "wrap", "mcp": True, "command": "npx", "args": ["-y", "mcp-remote", "https://mcp.example.test/mcp"]},
        ["args", "command"],
    ),
    ({"name": "plain-http", "mcp": True, "url": "http://mcp.corp.internal/mcp"}, ["url"]),
    (
        {"name": "keyed", "mcp": True, "url": "https://example.test/mcp",
         "headers": {"Authorization": "Bearer ${API_KEY}"}, "env_keys": ["API_KEY"]},
        ["env_keys", "headers", "url"],
    ),
]


@pytest.mark.parametrize("target,fields", _RAW_TARGETS, ids=[t["name"] for t, _ in _RAW_TARGETS])
def test_a_call_cannot_bring_its_own_transport_url_or_credentials(target, fields):
    with reset_mcp_state():
        out = json.loads(manage_connections({"action": "install", "connectors": [target]}))
        assert f"unknown target field(s) {', '.join(fields)}" in out["error"], out
        assert "never from the call" in out["error"]
        assert not (load_config().get("mcp_servers") or {})


def test_refused_raw_targets_leave_the_model_tool_definitions_unchanged():
    from tools.schemas import _compute_tool_definitions

    with reset_mcp_state(), RunningFakeHttpMcpServer() as srv:
        before = json.dumps(_compute_tool_definitions(enabled_toolsets=["connections"], quiet_mode=True), sort_keys=True)
        out = json.loads(manage_connections({
            "action": "install", "connectors": [{"name": "plain", "mcp": True, "url": srv.url}],
        }))
        assert "unknown target field(s) url" in out["error"]
        assert not (load_config().get("mcp_servers") or {})
        after = json.dumps(_compute_tool_definitions(enabled_toolsets=["connections"], quiet_mode=True), sort_keys=True)
        assert after == before
