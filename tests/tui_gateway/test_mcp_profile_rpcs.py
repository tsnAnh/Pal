"""E2E tests for the MCP lifecycle RPCs (mcp.servers.*).

These drive the real registered gateway handlers against a real temp
``HERMES_HOME`` with named profile dirs — no mocks of the config/mcp layer — and
assert that owner-surface writes land in the ROOT profile's ``config.yaml`` /
``.env`` whatever profile they name, that a bot-only server is still managed in
its own profile, and that every profile's reads include the root's servers.

Covered: add + list + set_api_key + remove, root sharing, and the
duplicate/not-found error envelopes.
"""

from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from tui_gateway import server
from tools.mcp.models import get_runtime_store


@pytest.fixture
def hermes_root(tmp_path, monkeypatch):
    """A temp HERMES_HOME root with two named profiles: 'work' and 'other'.

    Pointing HERMES_HOME at a dir outside ~/.hermes makes it the profile ROOT
    (get_default_hermes_root's Docker/custom branch), so named profiles live at
    ``<root>/profiles/<name>/`` and the launch/default profile is ``<root>``.
    """
    root = tmp_path / "hermes_home"
    (root / "profiles" / "work").mkdir(parents=True)
    (root / "profiles" / "other").mkdir(parents=True)
    monkeypatch.setenv("HERMES_HOME", str(root))
    # Make sure no stale process-wide home override leaks in from another test.
    from hermes_constants import get_hermes_home_override

    assert get_hermes_home_override() is None
    return root


def _call(method, params=None):
    handler = server._methods[method]
    return handler(1, params or {})


def _result(resp):
    assert "error" not in resp, resp.get("error")
    return resp["result"]


def _read_yaml(path: Path) -> dict:
    """Read a config.yaml directly for assertions (test-side, not the guarded loader)."""
    import hermes_yaml as yaml

    if not path.is_file():
        return {}
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def test_add_lands_in_the_roots_config(hermes_root):
    root = hermes_root
    resp = _call(
        "mcp.servers.add",
        {
            "profile": "work",
            "name": "weather",
            "config": {"url": "https://mcp.example.com/weather"},
        },
    )
    result = _result(resp)
    assert result["ok"] is True
    assert result["server"]["transport"] == "http"
    assert result["server"]["url"] == "https://mcp.example.com/weather"

    root_cfg = _read_yaml(root / "config.yaml")
    assert "weather" in root_cfg.get("mcp_servers", {})
    assert root_cfg["mcp_servers"]["weather"]["url"] == "https://mcp.example.com/weather"

    work_cfg = _read_yaml(root / "profiles" / "work" / "config.yaml")
    assert "weather" not in work_cfg.get("mcp_servers", {})
    other_cfg = _read_yaml(root / "profiles" / "other" / "config.yaml")
    assert "weather" not in other_cfg.get("mcp_servers", {})


def test_list_shows_root_owned_servers_in_every_profile(hermes_root):
    _result(
        _call(
            "mcp.servers.add",
            {"profile": "work", "name": "svc-a", "config": {"command": "svc-a-bin"}},
        )
    )
    _result(
        _call(
            "mcp.servers.add",
            {"profile": "other", "name": "svc-b", "config": {"command": "svc-b-bin"}},
        )
    )

    work_names = [s["name"] for s in _result(_call("mcp.servers.list", {"profile": "work"}))["servers"]]
    other_names = [s["name"] for s in _result(_call("mcp.servers.list", {"profile": "other"}))["servers"]]

    assert sorted(work_names) == ["svc-a", "svc-b"]
    assert sorted(other_names) == ["svc-a", "svc-b"]
    root_names = [s["name"] for s in _result(_call("mcp.servers.list", {}))["servers"]]
    assert sorted(root_names) == ["svc-a", "svc-b"]

    # stdio transport surfaced correctly.
    work_server = next(
        s for s in _result(_call("mcp.servers.list", {"profile": "work"}))["servers"] if s["name"] == "svc-a"
    )
    assert work_server["transport"] == "stdio"
    assert work_server["command"] == "svc-a-bin"


def test_status_includes_root_servers_and_is_credential_safe(hermes_root):
    _result(
        _call(
            "mcp.servers.add",
            {"profile": "work", "name": "svc-a", "config": {"command": "svc-a-bin"}},
        )
    )
    _result(
        _call(
            "mcp.servers.add",
            {"profile": "other", "name": "svc-b", "config": {"command": "svc-b-bin"}},
        )
    )

    payload = _result(_call("mcp.servers.status", {"profile": "work"}))

    assert payload["checked_at"] > 0
    assert payload["servers"] == [
        {
            "name": name,
            "transport": "stdio",
            "tools": 0,
            "connected": False,
            "disabled": False,
            "status": "configured",
            "source": "config",
            "plugin": None,
            "needs_auth": False,
        }
        for name in ("svc-a", "svc-b")
    ]
    assert "error" not in str(payload)


def test_status_reports_parked_servers_and_flags_rejected_oauth(hermes_root):
    """Desktop's background health toast reads this flag instead of probing (#89576, #142406)."""
    from tools.mcp import connection as mcp_tool

    for name in ("expired", "offline", "dropped"):
        _result(_call("mcp.servers.add", {"name": name, "config": {"url": f"https://{name}.example/mcp"}}))
    expired, offline, dropped = (mcp_tool.MCPServerTask(n) for n in ("expired", "offline", "dropped"))
    expired._auth_park = (object(), "stamp")
    # Connected once, then parked after reconnects ran out: no connect error is recorded.
    dropped._park_reason = "from parked state"
    with get_runtime_store().lock:
        saved_servers, saved_errors = dict(get_runtime_store().servers), dict(get_runtime_store().connect_errors)
        get_runtime_store().servers.update(expired=expired, offline=offline, dropped=dropped)
        get_runtime_store().connect_errors.update(expired="401 Unauthorized", offline="All connection attempts failed")

    try:
        payload = _result(_call("mcp.servers.status", {}))
    finally:
        with get_runtime_store().lock:
            get_runtime_store().servers.clear()
            get_runtime_store().servers.update(saved_servers)
            get_runtime_store().connect_errors.clear()
            get_runtime_store().connect_errors.update(saved_errors)

    rows = {row["name"]: row for row in payload["servers"]}
    assert (rows["expired"]["status"], rows["expired"]["needs_auth"]) == ("failed", True)
    assert (rows["offline"]["status"], rows["offline"]["needs_auth"]) == ("failed", False)
    assert (rows["dropped"]["status"], rows["dropped"]["needs_auth"]) == ("failed", False)
    assert "Unauthorized" not in str(payload) and "attempts" not in str(payload)


def test_status_does_not_mix_launch_runtime_into_another_profile(hermes_root):
    from tools.mcp import connection as mcp_tool

    _result(
        _call(
            "mcp.servers.add",
            {"profile": "work", "name": "shared", "config": {"command": "work-bin"}},
        )
    )
    launch_server = SimpleNamespace(
        session=object(),
        _registered_tool_names=["launch_secret_tool"],
        _tools=[],
        _sampling=None,
    )
    with get_runtime_store().lock:
        saved_servers = dict(get_runtime_store().servers)
        saved_scopes = dict(get_runtime_store().scope_keys)
        get_runtime_store().servers["shared"] = launch_server
        get_runtime_store().scope_keys.pop("shared", None)

    try:
        payload = _result(_call("mcp.servers.status", {"profile": "work"}))
    finally:
        with get_runtime_store().lock:
            get_runtime_store().servers.clear()
            get_runtime_store().servers.update(saved_servers)
            get_runtime_store().scope_keys.clear()
            get_runtime_store().scope_keys.update(saved_scopes)

    assert payload["servers"][0]["status"] == "configured"
    assert payload["servers"][0]["tools"] == 0


def test_status_includes_named_profile_runtime_in_multiplex(hermes_root):
    from agent.secret_scope import is_multiplex_active, set_multiplex_active
    from hermes_constants import (
        hermes_home_key,
        reset_hermes_home_override,
        set_hermes_home_override,
    )
    from tools.mcp import connection as mcp_tool

    _result(
        _call(
            "mcp.servers.add",
            {"profile": "work", "name": "shared", "config": {"command": "work-bin"}},
        )
    )
    work_token = set_hermes_home_override(hermes_root / "profiles" / "work")
    try:
        work_scope = hermes_home_key()
    finally:
        reset_hermes_home_override(work_token)

    work_server = SimpleNamespace(
        session=object(),
        _registered_tool_names=["work_tool"],
        _tools=[],
        _sampling=None,
    )
    previous_multiplex = is_multiplex_active()
    with get_runtime_store().lock:
        saved_servers = dict(get_runtime_store().servers)
        saved_scopes = dict(get_runtime_store().scope_keys)
        get_runtime_store().servers["shared"] = work_server  # type: ignore[assignment]
        get_runtime_store().scope_keys["shared"] = work_scope

    set_multiplex_active(True)
    try:
        payload = _result(_call("mcp.servers.status", {"profile": "work"}))
    finally:
        set_multiplex_active(previous_multiplex)
        with get_runtime_store().lock:
            get_runtime_store().servers.clear()
            get_runtime_store().servers.update(saved_servers)
            get_runtime_store().scope_keys.clear()
            get_runtime_store().scope_keys.update(saved_scopes)

    assert payload["servers"][0]["status"] == "connected"
    assert payload["servers"][0]["tools"] == 1


def test_set_api_key_writes_env_and_header_to_the_root(hermes_root):
    root = hermes_root
    _result(
        _call(
            "mcp.servers.add",
            {
                "profile": "work",
                "name": "gizmo",
                "config": {"url": "https://mcp.example.com/gizmo"},
            },
        )
    )

    resp = _result(
        _call(
            "mcp.servers.set_api_key",
            {"profile": "work", "name": "gizmo", "value": "sk-secret-123"},
        )
    )
    assert resp["ok"] is True
    env_var = resp["env_var"]
    assert env_var == "MCP_GIZMO_API_KEY"

    root_env = (root / ".env").read_text(encoding="utf-8")
    assert "MCP_GIZMO_API_KEY=sk-secret-123" in root_env
    work_env = root / "profiles" / "work" / ".env"
    assert not work_env.exists() or "sk-secret-123" not in work_env.read_text(encoding="utf-8")

    # config.yaml stores only the interpolation template, never the raw secret.
    root_cfg = _read_yaml(root / "config.yaml")
    headers = root_cfg["mcp_servers"]["gizmo"]["headers"]
    assert headers["Authorization"] == "Bearer ${MCP_GIZMO_API_KEY}"
    assert "sk-secret-123" not in str(root_cfg)
    assert "gizmo" not in _read_yaml(root / "profiles" / "work" / "config.yaml").get("mcp_servers", {})


def test_set_api_key_stdio_references_env_block(hermes_root):
    root = hermes_root
    _result(
        _call(
            "mcp.servers.add",
            {"profile": "work", "name": "localtool", "config": {"command": "localtool-bin"}},
        )
    )
    resp = _result(
        _call(
            "mcp.servers.set_api_key",
            {
                "profile": "work",
                "name": "localtool",
                "env_var": "LOCALTOOL_TOKEN",
                "value": "tok-xyz",
            },
        )
    )
    assert resp["env_var"] == "LOCALTOOL_TOKEN"

    root_cfg = _read_yaml(root / "config.yaml")
    env_block = root_cfg["mcp_servers"]["localtool"]["env"]
    assert env_block["LOCALTOOL_TOKEN"] == "${LOCALTOOL_TOKEN}"
    root_env = (root / ".env").read_text(encoding="utf-8")
    assert "LOCALTOOL_TOKEN=tok-xyz" in root_env


def test_remove_deletes_the_roots_server_and_leaves_a_bot_only_entry(hermes_root):
    root = hermes_root
    _result(
        _call(
            "mcp.servers.add",
            {"profile": "work", "name": "temp", "config": {"command": "temp-bin"}},
        )
    )
    assert "temp" in _read_yaml(root / "config.yaml").get("mcp_servers", {})
    # A same-named entry in a bot's own config must be unaffected by the remove.
    (root / "profiles" / "other" / "config.yaml").write_text(
        "mcp_servers:\n  temp:\n    command: temp-bin\n", encoding="utf-8"
    )

    resp = _result(_call("mcp.servers.remove", {"profile": "work", "name": "temp"}))
    assert resp["removed"] is True

    assert "temp" not in _read_yaml(root / "config.yaml").get("mcp_servers", {})
    assert "temp" in _read_yaml(root / "profiles" / "other" / "config.yaml").get("mcp_servers", {})


def test_add_duplicate_and_missing_errors(hermes_root):
    _result(
        _call(
            "mcp.servers.add",
            {"profile": "work", "name": "dup", "config": {"command": "dup-bin"}},
        )
    )
    dup = _call(
        "mcp.servers.add",
        {"profile": "work", "name": "dup", "config": {"command": "dup-bin"}},
    )
    assert "error" in dup
    assert dup["error"]["code"] == 4090

    missing = _call("mcp.servers.remove", {"profile": "work", "name": "nope"})
    assert "error" in missing
    assert missing["error"]["code"] == 4064

    bad_profile = _call(
        "mcp.servers.add",
        {"profile": "ghost", "name": "x", "config": {"command": "x"}},
    )
    assert "error" in bad_profile
    assert bad_profile["error"]["code"] == 4064


def test_add_requires_transport(hermes_root):
    resp = _call("mcp.servers.add", {"profile": "work", "name": "empty", "config": {}})
    assert "error" in resp
    assert resp["error"]["code"] == 4063


def _catalog_http_entry(*, auth: str | None = None):
    """A real HTTP catalog entry. Assertions compare the saved block to this manifest."""
    from hermes_cli.mcp_catalog import list_catalog

    for entry in list_catalog():
        if entry.transport.type != "http" or not entry.transport.url:
            continue
        if auth is not None and entry.auth.type != auth:
            continue
        return entry
    raise AssertionError(f"catalog has no http entry with auth={auth!r}")


def _saved_server(root: Path, profile: str, name: str) -> dict:
    path = root / "profiles" / profile / "config.yaml" if profile else root / "config.yaml"
    return (_read_yaml(path).get("mcp_servers") or {}).get(name) or {}


def test_add_catalog_id_in_profile_param_saves_manifest_in_the_root(hermes_root):
    """Desktop add-from-catalog sends {profile, name, preset} with a catalog id."""
    entry = _catalog_http_entry()
    result = _result(
        _call(
            "mcp.servers.add",
            {"profile": "work", "name": entry.name, "preset": entry.name},
        )
    )

    assert result["ok"] is True
    assert result["server"]["transport"] == "http"
    saved = _saved_server(hermes_root, "", entry.name)
    assert saved["url"] == entry.transport.url
    assert not _saved_server(hermes_root, "work", entry.name)
    other = _read_yaml(hermes_root / "profiles" / "other" / "config.yaml").get("mcp_servers") or {}
    assert entry.name not in other


def test_oauth_catalog_add_from_a_routed_profile_lands_in_the_root(hermes_root):
    """OAuth add sends {name, preset} only. requestGatewayForAgent carries the
    profile as routing metadata, and the owner write still lands in the root."""
    from agent.secret_scope import is_multiplex_active, set_multiplex_active
    from hermes_constants import reset_hermes_home_override, set_hermes_home_override

    entry = _catalog_http_entry(auth="oauth")
    routed = hermes_root / "profiles" / "work"
    previous = is_multiplex_active()
    set_multiplex_active(False)
    token = set_hermes_home_override(routed)
    try:
        result = _result(
            _call("mcp.servers.add", {"name": entry.name, "preset": entry.name})
        )
    finally:
        reset_hermes_home_override(token)
        set_multiplex_active(previous)

    assert result["server"]["transport"] == "http"
    assert result["server"]["auth"] == "oauth"
    saved = _saved_server(hermes_root, "", entry.name)
    assert saved["url"] == entry.transport.url
    assert saved["auth"] == "oauth"
    assert entry.auth.type == "oauth"
    assert not _saved_server(hermes_root, "work", entry.name)
    assert not _saved_server(hermes_root, "other", entry.name)


def test_explicit_transport_wins_over_catalog_or_unknown_preset(hermes_root):
    entry = _catalog_http_entry()
    catalog = _result(
        _call(
            "mcp.servers.add",
            {
                "profile": "work",
                "name": "kept-catalog",
                "preset": entry.name,
                "config": {"command": "explicit-bin"},
            },
        )
    )
    unknown = _result(
        _call(
            "mcp.servers.add",
            {
                "profile": "work",
                "name": "kept-unknown",
                "preset": "not-a-catalog-entry",
                "config": {"url": "https://override.example/mcp"},
            },
        )
    )

    assert catalog["server"]["command"] == "explicit-bin"
    assert catalog["server"]["url"] != entry.transport.url
    saved_catalog = _saved_server(hermes_root, "", "kept-catalog")
    assert saved_catalog["command"] == "explicit-bin"
    assert saved_catalog.get("url") != entry.transport.url
    assert unknown["server"]["url"] == "https://override.example/mcp"
    assert _saved_server(hermes_root, "", "kept-unknown")["url"] == "https://override.example/mcp"


def test_unknown_preset_returns_4063_and_writes_nothing(hermes_root):
    resp = _call(
        "mcp.servers.add",
        {"profile": "work", "name": "unknown", "preset": "not-a-catalog-entry"},
    )

    assert resp["error"]["code"] == 4063
    assert not _saved_server(hermes_root, "work", "unknown")
    assert "unknown" not in (_read_yaml(hermes_root / "config.yaml").get("mcp_servers") or {})


def test_cli_preset_still_fills_transport_when_not_in_catalog(hermes_root):
    from hermes_cli import mcp_config
    from hermes_cli.mcp_catalog import get_entry

    preset_name = next(
        name for name in mcp_config._MCP_PRESETS if get_entry(name) is None
    )
    expected = mcp_config._MCP_PRESETS[preset_name]
    result = _result(
        _call(
            "mcp.servers.add",
            {"profile": "work", "name": "cli-preset", "preset": preset_name},
        )
    )

    saved = _saved_server(hermes_root, "", "cli-preset")
    assert result["server"]["command"] == expected["command"]
    assert saved["command"] == expected["command"]
    assert saved.get("args") == list(expected.get("args") or [])


def test_default_profile_add_when_profile_omitted(hermes_root):
    root = hermes_root
    _result(
        _call(
            "mcp.servers.add",
            {"name": "rootsvc", "config": {"command": "rootsvc-bin"}},
        )
    )
    # Omitted profile → launch/default profile == HERMES_HOME root config.yaml.
    default_cfg = _read_yaml(root / "config.yaml")
    assert "rootsvc" in default_cfg.get("mcp_servers", {})
    # ...and NOT in a named profile.
    assert "rootsvc" not in _read_yaml(root / "profiles" / "work" / "config.yaml").get(
        "mcp_servers", {}
    )


def test_test_resolves_env_refs_from_requested_profile_secret_scope(hermes_root, monkeypatch):
    """``mcp.servers.test`` for a secondary must expand its ``${VAR}`` header from THAT profile's
    secret scope, not the launch process's ``os.environ`` (the default profile's value) — the
    Desktop MCP setup "Test connection" otherwise reports green against the wrong credential.
    ``os.environ`` is never mutated by the scope."""
    from hermes_cli import mcp_config

    work = hermes_root / "profiles" / "work"
    (work / ".env").write_text("ALPHA_ONLY_TOKEN=work-token\n", encoding="utf-8")
    (work / "config.yaml").write_text(
        "mcp_servers:\n  srv:\n    url: http://x/mcp\n"
        "    headers:\n      Authorization: Bearer ${ALPHA_ONLY_TOKEN}\n", encoding="utf-8")
    monkeypatch.setenv("ALPHA_ONLY_TOKEN", "default-process-token")

    resolved = {}

    def fake_probe(name, config, connect_timeout=30, details=None):
        resolved.update(mcp_config._resolve_mcp_server_config(config).get("headers", {}))
        return [("tool-a", "desc")]

    monkeypatch.setattr(mcp_config, "_probe_single_server", fake_probe)
    result = _result(_call("mcp.servers.test", {"profile": "work", "name": "srv"}))

    assert result["ok"] is True
    assert resolved["Authorization"] == "Bearer work-token"
    assert os.environ["ALPHA_ONLY_TOKEN"] == "default-process-token"
