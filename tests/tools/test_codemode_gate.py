"""The owner-level Codemode switch: read from the owner profile only, hides the tool from new
sessions, and refuses the tool at call time. Failure cases covered: a non-owner profile's own
``codemode.enabled`` taking effect; a disabled switch still running the handler; a plugin tool
leaking into ``tools[]`` while off; an unreadable owner config reading as on; a lookalike tool name
from a non-plugin caller being gated."""

from __future__ import annotations

import json
from pathlib import Path

import hermes_yaml as yaml
import pytest

from tools.codemode_gate import DISABLED_MESSAGE, codemode_enabled, gated_check_fn
from tools.registry import registry


def _write(home: Path, enabled) -> None:
    home.mkdir(parents=True, exist_ok=True)
    (home / "config.yaml").write_text(
        yaml.safe_dump({} if enabled is None else {"codemode": {"enabled": enabled}}), encoding="utf-8")


@pytest.fixture
def homes(tmp_path, monkeypatch):
    owner, bot = tmp_path / "root", tmp_path / "root" / "profiles" / "bot"
    owner.mkdir(parents=True)
    bot.mkdir(parents=True)
    monkeypatch.setenv("HERMES_HOME", str(bot))
    return owner, bot


@pytest.mark.parametrize(("owner_value", "bot_value", "expected"), [
    (True, False, True), (False, True, False), (None, True, False), ("yes", True, False)])
def test_only_the_owner_profile_decides(homes, owner_value, bot_value, expected):
    owner, bot = homes
    _write(owner, owner_value)
    _write(bot, bot_value)

    assert codemode_enabled(bot) is expected
    assert codemode_enabled(owner) is expected


def test_unreadable_owner_config_is_off(homes):
    owner, bot = homes
    (owner / "config.yaml").write_text("codemode: [unclosed", encoding="utf-8")

    assert codemode_enabled(bot) is False


def test_tool_is_hidden_from_new_sessions_until_the_owner_turns_it_on(homes):
    owner, _ = homes
    check = gated_check_fn("codemode", lambda: True, plugin_owned=True)

    _write(owner, False)
    assert check() is False
    _write(owner, True)
    assert check() is True


def test_the_plugins_own_check_still_applies_when_on(homes):
    owner, _ = homes
    _write(owner, True)

    assert gated_check_fn("codemode", lambda: False, plugin_owned=True)() is False


def test_other_tools_and_non_plugin_registrations_keep_their_check(homes):
    def probe() -> bool:
        return True

    assert gated_check_fn("web_search", probe, plugin_owned=True) is probe
    assert gated_check_fn("codemode", probe, plugin_owned=False) is probe


def test_disabled_codemode_refuses_before_its_handler_runs(homes):
    owner, bot = homes
    ran = []
    registry.register(name="codemode", toolset="codemode-fixture", schema={"name": "codemode", "parameters": {
        "type": "object", "properties": {}}}, handler=lambda args, **kw: ran.append(args) or json.dumps({"ok": True}))
    try:
        _write(owner, False)
        refused = json.loads(registry.dispatch("codemode", {}, scope=str(bot)))
        assert refused == {"error": DISABLED_MESSAGE} and ran == []

        _write(owner, True)
        assert json.loads(registry.dispatch("codemode", {}, scope=str(bot))) == {"ok": True}
        assert len(ran) == 1
    finally:
        registry.deregister("codemode")
