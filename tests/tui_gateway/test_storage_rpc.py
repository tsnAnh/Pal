from __future__ import annotations

import pytest

from hermes_cli.config_effective import load_user_config_effective
from tui_gateway import server, ws_legacy_fallback


@pytest.fixture
def root(tmp_path, monkeypatch):
    home = tmp_path / "hermes"
    for bot in (home, home / "profiles" / "alpha"):
        bot.mkdir(parents=True)
        (bot / "config.yaml").write_text("{}\n", encoding="utf-8")
    monkeypatch.setenv("HERMES_HOME", str(home))
    return home


def call(method, params=None):
    return server._methods[method](1, params or {})


def saved(root):
    return load_user_config_effective(root / "config.yaml", fail_closed=True).get("storage")


@pytest.mark.parametrize("params", [{"bot": "alpha", "limit_gb": -3}, {"bot": "alpha", "limit_gb": "lots"},
                                    {"bot": "ghost", "limit_gb": 9}])
def test_a_setting_that_makes_no_sense_is_refused_and_not_saved(root, params):
    assert "error" in call("storage.configure", params)
    assert saved(root) is None


def test_the_owner_raises_one_bots_limit_and_turns_clean_up_on(root):
    usage = call("storage.configure", {"bot": "alpha", "limit_gb": 9, "automatic_clean_up": True})["result"]
    assert usage["mode"] == "enforce" == saved(root)["mode"]
    assert {row["profile"]: row["limit_bytes"] // 10 ** 9 for row in usage["bots"]} == {"alpha": 9, "default": 5}


def test_a_bot_connection_learns_nothing_about_storage(root, monkeypatch):
    monkeypatch.setattr(ws_legacy_fallback, "connection_profile_home", lambda: root / "profiles" / "alpha")
    for method in ("storage.usage", "storage.clean.preview", "storage.clean", "storage.configure"):
        assert call(method, {"bot": "ghost"} if method == "storage.configure" else {})["error"]["code"] == 4403


def test_a_bot_that_was_never_measured_is_still_listed(root):
    assert {row["profile"]: row["measured"] for row in call("storage.usage")["result"]["bots"]} == {"alpha": False, "default": False}
