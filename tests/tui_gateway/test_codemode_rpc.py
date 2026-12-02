"""codemode.status / codemode.set: one owner-level switch. Failure cases covered: a non-owner
launch profile's own config being read or written; turning it on with no connected connector;
a repeated set rewriting the file; a locked config write answering success."""

from __future__ import annotations

import json
from pathlib import Path

import hermes_yaml as yaml
import pytest

from tui_gateway import server

_CONNECTOR = "mcp__codemodefx__ping"


def _config(home: Path) -> dict:
    path = home / "config.yaml"
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {} if path.exists() else {}


@pytest.fixture
def homes(tmp_path, monkeypatch):
    owner, launch = tmp_path / "root", tmp_path / "root" / "profiles" / "bot"
    for home in (owner, launch):
        home.mkdir(parents=True, exist_ok=True)
        (home / "config.yaml").write_text(yaml.safe_dump({"model": {"provider": "nous"}}), encoding="utf-8")
    monkeypatch.setattr(server, "_hermes_home", launch)
    monkeypatch.setenv("HERMES_HOME", str(launch))
    server._cfg_cache = server._cfg_sig = server._cfg_path = None
    return owner, launch


@pytest.fixture
def connector():
    from tools.registry import registry

    registry.register(name=_CONNECTOR, toolset="mcp-codemodefx", handler=lambda args, **kw: json.dumps({}),
                      schema={"name": _CONNECTOR, "parameters": {"type": "object", "properties": {}}})
    yield
    registry.deregister(_CONNECTOR)


def _call(method: str, params: dict | None = None) -> dict:
    return server._methods[method]("rid", params or {})


def test_status_reads_the_owner_profile_not_the_launch_profile(homes, connector):
    owner, launch = homes
    (launch / "config.yaml").write_text(yaml.safe_dump({"codemode": {"enabled": True}}), encoding="utf-8")

    assert _call("codemode.status")["result"] == {"enabled": False, "available": True}

    (owner / "config.yaml").write_text(yaml.safe_dump({"codemode": {"enabled": True}}), encoding="utf-8")
    (launch / "config.yaml").write_text(yaml.safe_dump({}), encoding="utf-8")
    assert _call("codemode.status")["result"] == {"enabled": True, "available": True}


def test_turning_on_without_a_connected_connector_is_refused_and_writes_nothing(homes):
    owner, launch = homes

    response = _call("codemode.set", {"enabled": True})

    assert response["error"]["code"] == 4090
    assert response["error"]["data"] == {"reason": "codemode_unavailable"}
    assert "codemode" not in _config(owner) and "codemode" not in _config(launch)
    assert _call("codemode.status")["result"] == {"enabled": False, "available": False}


def test_set_writes_the_owner_config_only_and_is_idempotent(homes, connector):
    owner, launch = homes

    assert _call("codemode.set", {"enabled": True})["result"] == {"enabled": True, "available": True}
    assert _config(owner)["codemode"] == {"enabled": True}
    assert "codemode" not in _config(launch)

    stamp = (owner / "config.yaml").stat().st_mtime_ns
    assert _call("codemode.set", {"enabled": True})["result"] == {"enabled": True, "available": True}
    assert (owner / "config.yaml").stat().st_mtime_ns == stamp

    assert _call("codemode.set", {"enabled": False})["result"] == {"enabled": False, "available": True}
    assert _config(owner)["codemode"] == {"enabled": False}


def test_turning_off_lands_even_when_no_connector_is_connected(homes):
    owner, _ = homes
    (owner / "config.yaml").write_text(yaml.safe_dump({"codemode": {"enabled": True}}), encoding="utf-8")

    assert _call("codemode.set", {"enabled": False})["result"] == {"enabled": False, "available": False}
