import json

import pytest

from tests.bot_desktop_lease import reset_lease
from tools.bot_desktop import lease


@pytest.fixture
def fresh_lease():
    reset_lease()
    yield lease
    reset_lease()


@pytest.fixture
def managed(monkeypatch):
    import tools.bot_handback_tool as tool

    monkeypatch.setattr(tool, "_is_bot_managed", lambda home=None: True)
    return tool


def test_request_lands_on_the_lease_and_is_broadcast(fresh_lease):
    seen = []
    off = fresh_lease.on_change(lambda key, value: seen.append(value))
    try:
        pending = fresh_lease.request_handback("  Sign in to\nExample to continue ")
    finally:
        off()
    assert pending.ask == "Sign in to Example to continue"
    assert pending.ask_at > 0
    assert pending.holder == fresh_lease.AGENT
    assert [v.ask for v in seen] == ["Sign in to Example to continue"]
    assert fresh_lease.get().ask == pending.ask


def test_ask_is_capped_and_public(fresh_lease):
    pending = fresh_lease.request_handback("x" * 1000)
    assert len(pending.ask) == fresh_lease.MAX_ASK_CHARS
    view = fresh_lease.public_view(pending)
    assert view["ask"] == pending.ask and view["ask_at"] == pending.ask_at


def test_ask_survives_takeover_and_release_until_resolved(fresh_lease):
    asked = fresh_lease.request_handback("Solve the CAPTCHA")
    fresh_lease.acquire("viewer-1", reason=asked.ask)
    assert fresh_lease.get().ask == "Solve the CAPTCHA"
    assert fresh_lease.get().reason == "Solve the CAPTCHA"
    fresh_lease.release("viewer-1")
    still = fresh_lease.get()
    assert still.holder == fresh_lease.AGENT and still.ask == "Solve the CAPTCHA"
    resolved = fresh_lease.resolve_ask(ask_at=asked.ask_at)
    assert resolved.ask == "" and resolved.ask_at == 0.0


def test_resolve_ignores_a_stale_card_and_a_missing_ask(fresh_lease):
    first = fresh_lease.request_handback("Sign in")
    second = fresh_lease.request_handback("Enter the code")
    epoch = fresh_lease.get().epoch
    assert fresh_lease.resolve_ask(ask_at=first.ask_at).ask == "Enter the code"
    assert fresh_lease.get().epoch == epoch
    assert fresh_lease.resolve_ask(ask_at=second.ask_at).ask == ""
    epoch = fresh_lease.get().epoch
    fresh_lease.resolve_ask()
    assert fresh_lease.get().epoch == epoch


def test_tool_records_the_ask_and_tells_the_model_to_stop(fresh_lease, managed):
    out = json.loads(managed.request_handback_tool("Sign in to Example to continue"))
    assert out["success"] and out["status"] == "waiting_for_person"
    assert out["reason"] == "Sign in to Example to continue"
    assert out["requested_at"] == fresh_lease.get().ask_at
    assert out["person_in_control"] is False
    assert "End your turn" in out["next"]


def test_tool_reports_a_person_already_in_control(fresh_lease, managed):
    fresh_lease.acquire("viewer-1")
    out = json.loads(managed.request_handback_tool("Sign in"))
    assert out["person_in_control"] is True
    assert fresh_lease.get().holder == fresh_lease.HUMAN


def test_the_page_of_an_ask_stays_inside_the_gateway_and_ends_with_the_ask(fresh_lease, managed):
    managed.request_handback_tool("Sign in", url="https://example.com/login?next=/billing")
    asked = fresh_lease.get()
    assert asked.ask_url == "https://example.com/login?next=/billing"
    assert "ask_url" not in fresh_lease.public_view(asked)
    assert fresh_lease.resolve_ask(ask_at=asked.ask_at).ask_url == ""


@pytest.mark.parametrize("url", ["file:///etc/passwd", "javascript:alert(1)", "example.com/login"])
def test_tool_refuses_a_page_that_is_not_a_web_address(fresh_lease, managed, url):
    assert "url must be" in json.loads(managed.request_handback_tool("Sign in", url=url))["error"]
    assert fresh_lease.get().ask == ""


def test_no_ask_is_left_behind_when_the_screen_cannot_start(fresh_lease, managed, monkeypatch):
    monkeypatch.setattr(managed.runtime, "ensure_started_for_tool", lambda: "not enough free memory")
    assert "not enough free memory" in json.loads(managed.request_handback_tool("Sign in"))["error"]
    assert fresh_lease.get().ask == ""


def test_a_fresh_ask_waits_for_the_person_and_an_old_one_does_not(fresh_lease, monkeypatch):
    assert fresh_lease.awaits_person() is False
    asked = fresh_lease.request_handback("Sign in")
    assert fresh_lease.awaits_person() is True
    monkeypatch.setattr(fresh_lease.time, "time", lambda: asked.ask_at + fresh_lease.ASK_HOLD_S + 1)
    assert fresh_lease.awaits_person() is False


def test_an_ask_keeps_only_the_tab_of_the_task_that_asked(fresh_lease, managed, monkeypatch):
    from tools import browser_session

    monkeypatch.setattr(managed.runtime, "ensure_started_for_tool", lambda: None)
    monkeypatch.setattr(managed.browser, "open_ask_page", lambda: None)
    monkeypatch.setattr(browser_session, "shares_bot_desktop_browser", lambda info: True)
    managed.registry.dispatch("request_handback", {"reason": "Sign in"}, task_id="asking")
    assert "ask_task" not in fresh_lease.public_view(fresh_lease.get())
    assert browser_session.human_holds_shared_browser({}, "asking") is True
    assert browser_session.human_holds_shared_browser({}, "finished") is False
    fresh_lease.acquire("viewer-1")
    assert browser_session.human_holds_shared_browser({}, "finished") is True


@pytest.mark.parametrize("running, opened", [(False, 1), (True, 0)])
def test_the_asked_page_is_opened_only_on_a_closed_browser(fresh_lease, monkeypatch, running, opened):
    from tools.bot_desktop import browser, chrome_profile, runtime

    spawned = []
    monkeypatch.setattr(runtime, "host_published_env", lambda: {"DISPLAY": ":20"})
    monkeypatch.setattr(browser, "dock_launch", lambda: ("/opt/chrome", "/udd"))
    monkeypatch.setattr(chrome_profile, "chrome_running", lambda udd: running)
    monkeypatch.setattr(browser.subprocess, "Popen", lambda argv, **kw: spawned.append(argv))
    browser.open_ask_page()
    assert spawned == []
    fresh_lease.request_handback("Sign in", url="https://example.com/login")
    browser.open_ask_page()
    assert len(spawned) == opened
    assert all(argv[-1] == "https://example.com/login" for argv in spawned)


@pytest.mark.parametrize("ask_url, expected", [
    ("https://example.com/login", "/json/activate/second"),
    ("https://example.com/other", "/json/activate/first"),
    ("https://elsewhere.test/login?a=1", "/json/new?https%3A%2F%2Felsewhere.test%2Flogin%3Fa%3D1"),
])
def test_an_open_browser_fronts_the_tab_the_bot_asked_about(ask_url, expected):
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from tools.bot_desktop import browser

    tabs = [{"id": "first", "type": "page", "url": "https://example.com/home"},
            {"id": "second", "type": "page", "url": "https://example.com/login"}]
    seen = []

    class Devtools(BaseHTTPRequestHandler):
        def _answer(self):
            seen.append(self.path)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(tabs).encode())

        do_GET = do_PUT = _answer

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Devtools)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        browser._show_tab(server.server_port, ask_url)
    finally:
        server.shutdown()
        server.server_close()
    assert seen == ["/json/list", expected]


def test_tool_refuses_an_empty_reason(fresh_lease, managed):
    out = json.loads(managed.request_handback_tool("   "))
    assert "reason is required" in out["error"]
    assert fresh_lease.get().ask == ""


def test_tool_is_offered_only_to_bot_profiles(monkeypatch, tmp_path):
    import tools.bot_handback_tool as tool
    from toolsets import _HERMES_CORE_TOOLS, TOOLSETS

    assert "request_handback" in _HERMES_CORE_TOOLS, "a bot signs in from its routines and chat platforms too"
    assert "request_handback" in TOOLSETS["browser"]["tools"]
    root = tmp_path / ".hermes"
    bot = root / "profiles" / "scout"
    plain = root / "profiles" / "work"
    bot.mkdir(parents=True)
    plain.mkdir(parents=True)
    (bot / "profile.yaml").write_text("ui_meta:\n  hermes-bots:\n    shape: cloud\n", encoding="utf-8")

    monkeypatch.setattr(tool, "get_hermes_home", lambda: str(plain))
    assert tool.check_request_handback() is False
    monkeypatch.setattr(tool, "get_hermes_home", lambda: str(bot))
    assert tool.check_request_handback() is True


def test_bot_prompt_says_to_hand_back_instead_of_bypassing():
    from tools.bot_mode_probe import _HANDBACK_PARAGRAPH

    assert "request_handback" in _HANDBACK_PARAGRAPH
    assert "CAPTCHA" in _HANDBACK_PARAGRAPH and "Never try" in _HANDBACK_PARAGRAPH


def _rpc(method, params):
    from tui_gateway import server

    return server.handle_request({"jsonrpc": "2.0", "id": 3, "method": method, "params": params})


def test_resolve_rpc_clears_only_the_named_ask(fresh_lease):
    asked = fresh_lease.request_handback("Sign in")
    stale = _rpc("display.lease.resolve", {"ask_at": asked.ask_at - 1})
    assert stale["result"]["lease"]["ask"] == "Sign in"
    done = _rpc("display.lease.resolve", {"ask_at": asked.ask_at})
    assert done["result"]["lease"]["ask"] == ""


def test_resolve_rpc_rejects_a_malformed_ask_at(fresh_lease):
    fresh_lease.request_handback("Sign in")
    bad = _rpc("display.lease.resolve", {"ask_at": "soon"})
    assert bad["error"]["data"]["code"] == "bad_ask_at"
    assert fresh_lease.get().ask == "Sign in"
