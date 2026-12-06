"""``request_close`` talks to X in a child that gets only DISPLAY and XAUTHORITY, so one gateway serving many
profiles never has its own environment swapped, and a stuck display cannot hold the caller past the deadline."""

from __future__ import annotations

import os
import subprocess

from tools.bot_desktop import x11_browser


def test_child_gets_only_the_profiles_display_and_the_gateway_env_is_untouched(monkeypatch):
    monkeypatch.setenv("XAUTHORITY", "/gateway/launch-profile")
    seen = {}

    def fake_run(argv, **kwargs):
        seen.update(argv=argv, env=kwargs["env"], timeout=kwargs["timeout"])
        return subprocess.CompletedProcess(argv, 0)
    monkeypatch.setattr(subprocess, "run", fake_run)

    assert x11_browser.request_close(4242, {"DISPLAY": ":31", "XAUTHORITY": "/p/xauth", "HOME": "/leak"})
    assert seen["env"] == {"DISPLAY": ":31", "XAUTHORITY": "/p/xauth"}
    assert seen["argv"][-1] == "4242" and "-I" in seen["argv"]
    assert seen["timeout"] <= 1.0
    assert os.environ["XAUTHORITY"] == "/gateway/launch-profile"


def test_no_window_slow_display_or_missing_display_report_false(monkeypatch):
    def run_with(code):
        monkeypatch.setattr(subprocess, "run", lambda argv, **kw: subprocess.CompletedProcess(argv, code))
        return x11_browser.request_close(4242, {"DISPLAY": ":31"})
    assert run_with(1) is False and run_with(2) is False

    def hang(argv, **kwargs):
        raise subprocess.TimeoutExpired(argv, kwargs["timeout"])
    monkeypatch.setattr(subprocess, "run", hang)
    assert x11_browser.request_close(4242, {"DISPLAY": ":31"}) is False
    assert x11_browser.request_close(4242, {}) is False
    assert x11_browser.request_close(1, {"DISPLAY": ":31"}) is False
