"""The owner's 1Password connection, against a stand-in ``op`` (made-up token, passwords and vaults).

- One checked token serves the install; a bad one never replaces it, and only an allowed bot can use it.
- What 1Password answers with becomes fixed plain text, never its own output.
- A planted token, saved password and typed password reach no result, log line, error or bot shell.
"""

from __future__ import annotations

import json
import logging
import os
import stat
from contextlib import nullcontext
from unittest.mock import patch

import pytest

from agent.redact_vault_values import redact_registered_vault_values
from agent.vault_backends import onepassword, onepassword_connection, unlock
from agent.vault_backends.base import UnlockRequired, VaultSourceError
from agent.vault_backends.onepassword import OnePasswordLoginBackend, connect, forget_listings
from agent.vault_backends.onepassword_sign_in import SignIn
from tests.tools._child_env_fixtures import observe_child

pytestmark = pytest.mark.platforms("posix")  # the stand-in op is a shebang script; the backend is host-agnostic

TOKEN = "ops_PLANTED-token-71c4"
BAD_TOKEN = "ops_PLANTED-bad-token-19af"
SAVED_PASSWORD = "PLANTED-saved-pw-08e2"
TYPED_PASSWORD = "PLANTED-typed-pw-5b9d"
SECRETS = (TOKEN, BAD_TOKEN, SAVED_PASSWORD, TYPED_PASSWORD)
SITE = "https://shop.example.com"

_FAKE_OP = r'''#!/usr/bin/env python3
import json, os, sys
here = os.path.dirname(os.path.abspath(__file__))
argv = sys.argv[1:]
stdin = sys.stdin.read()
with open(os.path.join(here, "op.log"), "a") as log:
    log.write(json.dumps({"argv": argv, "stdin": stdin}) + "\n")
state = json.load(open(os.path.join(here, "state.json")))
def value(flag):
    for i, a in enumerate(argv):
        if a == flag: return argv[i + 1]
        if a.startswith(flag + "="): return a.split("=", 1)[1]
def fail(text):
    sys.stderr.write(text + "\n"); sys.exit(1)
if os.environ.get("OP_SERVICE_ACCOUNT_TOKEN") != state["token"]:
    fail("[ERROR] failed to DecodeSACredentials for " + str(os.environ.get("OP_SERVICE_ACCOUNT_TOKEN")))
if state.get("fail"):
    fail(state["fail"] + " " + state["token"])
verb = argv[:2]
if verb == ["vault", "list"]:
    print(json.dumps([{"id": v, "name": v.title(), "items": n} for v, n in state["vaults"].items()])); sys.exit(0)
vault = value("--vault")
def category(item):
    return item.get("category", "LOGIN")
if verb == ["item", "list"]:
    wanted = value("--categories").upper().replace(" ", "_")
    print(json.dumps([{k: v for k, v in i.items() if k != "fields"} for i in state["items"] if category(i) == wanted]))
    sys.exit(0)
if verb == ["item", "get"]:
    found = [i for i in state["items"] if i["id"] == argv[2] and i["vault"]["id"] == vault]
    if not found:
        fail('"%s" isn\'t an item in the "%s" vault' % (argv[2], vault))
    if value("--format") == "json":
        print(json.dumps({**found[0], "category": state.get("get_category") or category(found[0])})); sys.exit(0)
    print("123456" if "--otp" in argv else state["password"]); sys.exit(0)
if verb == ["item", "create"]:
    if vault in state["read_only"]:
        fail("[ERROR] (403) Forbidden (Missing Permission): You do not have permission to perform this action")
    if json.loads(stdin)["category"] == "SECURE_NOTE":
        print(json.dumps({"id": "probe", "vault": {"id": vault}})); sys.exit(0)
    made = {"id": "new" + vault, "title": value("--title"), "vault": {"id": vault}, "urls": [{"href": value("--url")}],
            "additional_information": json.loads(stdin)["fields"][0]["value"]}
    state["items"].append(made)
    json.dump(state, open(os.path.join(here, "state.json"), "w"))
    print(json.dumps({**made, "fields": json.loads(stdin)["fields"]})); sys.exit(0)
if verb == ["item", "delete"]:
    sys.exit(0)
sys.exit(2)
'''


def _item(item_id: str, vault: str, url: str = SITE + "/login") -> dict:
    return {"id": item_id, "title": item_id, "vault": {"id": vault}, "urls": [{"href": url}],
            "additional_information": "jane@example.com"}


class FakeOp:
    def __init__(self, folder):
        self.exe, self.folder = folder / "op", folder
        self.exe.write_text(_FAKE_OP, encoding="utf-8")
        self.exe.chmod(self.exe.stat().st_mode | stat.S_IXUSR)
        self.state = {"token": TOKEN, "password": SAVED_PASSWORD, "read_only": [],
                      "vaults": {"family": 3, "pal": 0}, "items": [_item("shop", "family")]}
        self.set()

    def set(self, **changes) -> None:
        self.state.update(changes)
        (self.folder / "state.json").write_text(json.dumps(self.state), encoding="utf-8")

    def calls(self, *verb: str) -> list[dict]:
        log = self.folder / "op.log"
        rows = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []
        return [r for r in rows if r["argv"][:len(verb)] == list(verb)]


@pytest.fixture
def op(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.delenv("OP_SERVICE_ACCOUNT_TOKEN", raising=False)
    folder = tmp_path / "bin"
    folder.mkdir()
    fake = FakeOp(folder)
    (home / "config.yaml").write_text(json.dumps({"vault": {
        "onepassword": {"binary_path": str(fake.exe)}, "bitwarden": {"enabled": False}}}), encoding="utf-8")
    forget_listings()
    unlock.lock()
    yield fake
    forget_listings()
    unlock.lock()


@pytest.fixture
def allowed(op):
    from tools.connector_access import grants, record
    grants.set_allowed(record.ROOT_BOT, "onepassword", True)


def _connect(op: FakeOp, token: str = TOKEN):
    return connect(token, {"binary_path": str(op.exe)})


def _backend(op: FakeOp, sign_in: SignIn | None = None) -> OnePasswordLoginBackend:
    return OnePasswordLoginBackend({"binary_path": str(op.exe)}, sign_in)


def _tool(name: str, *args, **kwargs) -> dict:
    from tools import browser_vault_tool

    return json.loads(getattr(browser_vault_tool, name)(*args, **kwargs))


def test_the_check_stores_vault_names_counts_and_where_new_logins_go(op):
    connection = _connect(op)
    assert [(v.name, v.items) for v in connection.vaults] == [("Family", 3), ("Pal", 0)]
    assert connection.save_vault == "pal"  # first choice by name
    assert onepassword_connection.load() == connection
    probed = [c["argv"] for c in op.calls("item")]
    assert [a[1] for a in probed] == ["create", "delete"]  # no item was listed or read, and the probe is gone


def test_no_vault_name_is_required_and_the_first_writable_one_is_used(op):
    op.set(vaults={"family": 1, "work": 2}, read_only=["family"])
    assert _connect(op).save_vault == "work"
    op.set(read_only=["family", "work"])
    assert _connect(op).save_vault is None  # a token that can only read still connects


@pytest.mark.parametrize("change, token, error_type", [
    ({}, "not a token", "sign_in_rejected"),
    ({}, "--account=x", "sign_in_rejected"),
    ({}, BAD_TOKEN, "sign_in_rejected"),
    ({"vaults": {}}, TOKEN, "no_vault"),
    ({"fail": "[ERROR] dial tcp: i/o timeout"}, TOKEN, "unreachable"),
    ({"fail": "[ERROR] (429) Too Many Requests"}, TOKEN, "rate_limited"),
])
def test_a_failed_check_names_the_cause_and_keeps_the_working_token(op, change, token, error_type):
    working = _connect(op)
    op.set(**change)
    with pytest.raises(VaultSourceError) as failed:
        _connect(op, token)
    assert failed.value.error_type == error_type
    assert not [s for s in SECRETS if s in str(failed.value)]
    assert onepassword_connection.load() == working


def test_a_new_token_keeps_the_owners_choices_and_disconnect_deletes_it(op):
    _connect(op)
    onepassword_connection.change_modes(fill_mode="ask", save_mode="off")
    assert (_connect(op).fill_mode, onepassword_connection.load().save_mode) == ("ask", "off")
    assert onepassword_connection.disconnect() is True
    assert onepassword_connection.load() is None and onepassword_connection.disconnect() is False


def test_one_token_serves_every_profile_and_no_bot_can_read_or_copy_it(op, tmp_path, monkeypatch):
    from agent.file_safety import get_read_block_error, is_write_denied
    from agent.vault_store import get_vault_store
    from hermes_cli.profiles import create_profile

    _connect(op)
    assert get_vault_store().list_items() == []
    stored = tmp_path / "home" / "vault" / "onepassword"
    for file in [f for f in stored.iterdir() if f.is_file()]:
        assert TOKEN.encode() not in file.read_bytes()
        assert get_read_block_error(str(file)) and is_write_denied(str(file))
    clone = create_profile("copy", clone_from="default", clone_all=True, no_alias=True)
    assert not (clone / "vault" / "onepassword").exists()
    monkeypatch.setenv("HERMES_HOME", str(clone))
    assert onepassword_connection.load().token == TOKEN


def test_a_bot_without_permission_never_reaches_the_owners_token(op):
    _connect(op)
    before = len(op.calls())
    assert _tool("browser_vault_list")["needs_permission"] == [{"backend": "onepassword", "display_name": "1Password"}]
    assert _tool("browser_vault_fill", "op:shop")["error_type"] == "needs_permission"
    assert _save_on_page()["saved_in"] == "Pal vault"
    assert len(op.calls()) == before


def test_the_owner_allows_1password_for_one_bot_and_can_take_it_back(op):
    from tools.connector_access import grants, record, requests

    _connect(op)
    refused = _tool("browser_vault_fill", "op:shop")
    assert refused["error_type"] == "needs_permission" and "The owner has a card in Pal" in refused["error"]
    (card,) = requests.pending(record.root_home())
    assert card.connector == "onepassword"

    grants.set_allowed("another-bot", "onepassword", True)
    assert not _backend(op).is_unlocked()
    grants.set_allowed(record.ROOT_BOT, "onepassword", True)
    assert _backend(op).get_meta("op:shop") is not None

    grants.set_allowed(record.ROOT_BOT, "onepassword", False)
    before = len(op.calls())
    assert _tool("browser_vault_fill", "op:shop")["error_type"] == "needs_permission"
    record.record_path().write_text("{")
    assert _tool("browser_vault_fill", "op:shop")["error_type"] == "needs_permission"
    assert len(op.calls()) == before


def test_a_token_1password_no_longer_accepts_asks_the_owner_to_connect_again(op, allowed):
    _connect(op)
    op.set(fail="[ERROR] Forbidden (Service Account Deleted)")
    assert _tool("browser_vault_fill", "op:shop")["error_type"] == "sign_in_rejected"
    assert onepassword_connection.load().rejected
    asked = len(op.calls())
    assert "connect 1Password again" in _tool("browser_vault_list")["errors"][0]["error"]
    assert len(op.calls()) == asked
    op.set(fail=None)
    assert not _connect(op).rejected


def test_names_are_remembered_briefly_and_a_new_item_is_still_found(op, allowed, monkeypatch):
    _connect(op)
    for _ in range(3):
        _backend(op).list_items()
        _backend(op).resolve_password("op:shop")
    assert len(op.calls("item", "list")) == 1
    op.set(items=[*op.state["items"], _item("fresh", "family")])
    assert _backend(op).get_meta("op:fresh") is not None
    assert len(op.calls("item", "list")) == 2
    monkeypatch.setattr(onepassword.time, "monotonic", lambda now=onepassword.time.monotonic():
                        now + onepassword.LISTING_TTL_S + 60)
    _backend(op).list_items()
    assert len(op.calls("item", "list")) == 3
    assert not any(secret in repr(onepassword._listings) for secret in SECRETS)


@pytest.mark.parametrize("stderr, error_type, says", [
    ("[ERROR] (429) Too Many Requests: You've reached the maximum number of this type of requests this 1Password account "
     "is allowed to make. Please retry in 23 hours and 59 minutes or try other requests.",
     "rate_limited", "used up. Try again in 23 hours and 59 minutes."),
    ("[ERROR] dial tcp: lookup example.1password.com: no such host", "unreachable", "could not be reached"),
    ("[ERROR] (403) Forbidden (Missing Permission)", "no_access", "does not allow this"),
    ("[ERROR] something new", "backend_unavailable", "could not complete"),
])
def test_every_failure_is_plain_text_without_1passwords_own_words(op, allowed, stderr, error_type, says):
    _connect(op)
    op.set(fail=stderr)
    [error] = _tool("browser_vault_list")["errors"]
    filled = _tool("browser_vault_fill", "op:shop")
    assert filled["error_type"] == error_type and says in filled["error"] and error["error"] == filled["error"]
    assert "[ERROR]" not in json.dumps([error, filled]) and TOKEN not in json.dumps([error, filled])


def test_the_backend_works_with_any_sign_in(op):

    class OtherSignIn(SignIn):
        live = True

        def signed_in(self):
            return self.live

        def credentials(self):
            return {"OP_SERVICE_ACCOUNT_TOKEN": TOKEN} if self.live else None

        def refused(self, *, rejected):
            self.live = False
            return True

    sign_in = OtherSignIn()
    assert [m.id for m in _backend(op, sign_in).list_items()] == ["op:shop"]
    op.set(fail="[ERROR] session expired, sign in again")
    with pytest.raises(UnlockRequired):
        _backend(op, sign_in).resolve_password("op:shop")
    assert not sign_in.signed_in()


@pytest.mark.parametrize("source, terminal", [("ios", False), ("gui", False), ("acp", False), ("cli", True), ("tui", True)])
def test_only_a_terminal_is_offered_the_master_password(op, monkeypatch, source, terminal):
    from types import SimpleNamespace

    asked = []
    unlock.set_unlock_prompt_callback(lambda name, display: asked.append(name) or "")
    try:
        with patch("gateway.session_policy.active_policy", return_value=SimpleNamespace(source=source)), \
             patch("approval.context._no_user_can_answer", return_value=False):
            listed = _tool("browser_vault_list")
            filled = _tool("browser_vault_fill", "op:shop")
    finally:
        unlock.set_unlock_prompt_callback(None)
    if terminal:
        assert "needs_permission" not in listed and listed["locked"][0]["backend"] == "onepassword"
        assert filled["error_type"] == "unlock_cancelled" and asked == ["onepassword"]
    else:
        assert "locked" not in listed
        assert listed["needs_permission"] == [{"backend": "onepassword", "display_name": "1Password"}]
        assert filled["error_type"] == "needs_permission" and "locked" not in filled["error"] and asked == []


def _save_on_page(origin: str = SITE) -> dict:
    from tools import browser_vault_tool

    unlock.set_save_login_prompt_callback(lambda _origin, _site: {"identifier": "new@example.com", "password": TYPED_PASSWORD})
    try:
        with patch.object(browser_vault_tool, "_current_page_origin", return_value=origin), \
             patch.object(browser_vault_tool, "browser_vault_fill", return_value='{"success": true}'), \
             patch("agent.vault_backends.unlock.can_prompt_here", return_value=True):
            return _tool("browser_vault_save_login")
    finally:
        unlock.set_save_login_prompt_callback(None)


def _local_items():
    from agent.vault_store import get_vault_store

    return get_vault_store().list_items()


def _consent(answer: str):
    asked = []
    return asked, patch("approval.prompt.request_elicitation_consent",
                        side_effect=lambda *_args, **kw: asked.append(kw["surface"]) or answer)


@pytest.mark.parametrize("mode, answer, saved_in, asks", [
    ("auto", "decline", "1Password", 0), ("ask", "accept", "1Password", 1), ("ask", "decline", "Pal vault", 1),
    ("off", "accept", "Pal vault", 0)])
def test_a_typed_login_goes_where_the_owner_chose(op, allowed, mode, answer, saved_in, asks):
    _connect(op)
    onepassword_connection.change_modes(save_mode=mode)
    asked, consent = _consent(answer)
    with consent:
        out = _save_on_page()
    assert out["saved_in"] == saved_in and len(asked) == asks
    created = [c for c in op.calls("item", "create") if TYPED_PASSWORD in c["stdin"]]
    assert all(TYPED_PASSWORD not in json.dumps(c["argv"]) for c in op.calls())
    if saved_in == "1Password":
        assert out["handle"] == "op:newpal" and _local_items() == [] and len(created) == 1
        assert _backend(op).get_meta("op:newpal").allowed_origins == (SITE,)
    else:
        assert [m.origin for m in _local_items()] == [SITE] and created == []


@pytest.mark.parametrize("mode, answer, error_type", [
    ("off", "accept", "turned_off"), ("ask", "decline", "use_declined"), ("ask", "accept", None)])
def test_sign_in_and_codes_follow_the_owners_choice_before_anything_is_read(op, allowed, mode, answer, error_type):
    _connect(op)
    onepassword_connection.change_modes(fill_mode=mode)
    asked, consent = _consent(answer)
    with consent:
        filled, _written = _fill_on_page()
        code = _enter_code_on_page()
    assert filled.get("error_type") == code.get("error_type") == error_type
    assert filled["success"] is code["success"] is (error_type is None)
    assert len(op.calls("item", "get")) == (0 if error_type else 2)
    assert asked == ([] if mode == "off" else ["vault-login"] * 2)


def test_a_typed_login_stays_in_the_pal_vault_when_1password_will_not_take_it(op, allowed):
    op.set(read_only=["family", "pal"])
    _connect(op)
    read_only = _save_on_page()
    assert read_only["saved_in"] == "Pal vault" and "can only read" in read_only["note"]
    op.set(read_only=[])
    _connect(op)
    op.set(fail="[ERROR] (429) Too Many Requests")
    assert "limit" in _save_on_page("https://other.example.com")["note"]
    assert [m.origin for m in _local_items()] == [SITE, "https://other.example.com"]


@pytest.mark.parametrize("mode, read_only, saved_in, says", [
    ("auto", False, "1Password", "saved in 1Password"), ("ask", False, "1Password", "saved in 1Password"),
    ("ask", True, "Pal vault", "can only read"), ("off", False, "Pal vault", "")])
def test_the_owners_submit_of_the_apps_sign_in_form_is_the_approval(op, allowed, mode, read_only, saved_in, says):
    from gateway.secure_form_vault import commit, plan_writes
    from tools.secure_form_spec import parse_spec

    op.set(read_only=["family", "pal"] if read_only else [])
    _connect(op)
    onepassword_connection.change_modes(save_mode=mode)
    asked, consent = _consent("decline")
    spec = parse_spec({"kind": "credential", "title": "Shop", "site": SITE + "/login", "fields": [
        {"id": "email", "label": "Email", "secret": False, "role": "email"},
        {"id": "pw", "label": "Password", "role": "password"}, {"id": "pin", "label": "PIN"}]})
    with consent:
        done = commit(plan_writes(spec, {"email": "new@example.com", "pw": TYPED_PASSWORD, "pin": "4821-made-up"}))
    kinds = {m.id: m.kind for m in _local_items()}
    assert kinds[done.handles["pin"]] == "api_key"
    assert done.handles["pw"] == done.handles["email"]
    assert (kinds.get(done.handles["pw"]) == "login") is (saved_in == "Pal vault")
    assert (done.handles["pw"] == "op:newpal") is (saved_in == "1Password")
    assert asked == [] and "not approved" not in done.note
    assert says in done.note if says else done.note == ""
    assert TYPED_PASSWORD not in repr(done)


CONTROLS = [{"autocomplete": "email", "formIndex": 0, "index": 0, "label": "", "name": "email", "type": "email"},
            {"autocomplete": "current-password", "formIndex": 0, "index": 1, "label": "", "name": "pw", "type": "password"}]
CODE_CONTROLS = [{"autocomplete": "one-time-code", "formIndex": 0, "index": 0, "label": "", "name": "otp", "type": "text"}]


def _on_page(controls, call) -> tuple[dict, list[str]]:
    from tools import browser_vault_tool

    written = []

    def page_write(_task, script):
        written.append(script)
        landed = "reverted" in script
        return {"success": True, "result": json.dumps({"landed": 1, "reverted": 0, "missing": []} if landed else {"filled": 1})}

    with patch.object(browser_vault_tool, "_current_page_origin", return_value=SITE), \
         patch.object(browser_vault_tool, "_eval_js", return_value={"success": True, "result": json.dumps(controls)}), \
         patch.object(browser_vault_tool, "_eval_js_secret", side_effect=page_write):
        return call(), written


def _fill_on_page() -> tuple[dict, list[str]]:
    return _on_page(CONTROLS, lambda: _tool("browser_vault_fill", "op:shop", with_identifier=False))


def _enter_code_on_page() -> dict:
    return _on_page(CODE_CONTROLS, lambda: _tool("browser_vault_enter_code", "op:shop"))[0]


@pytest.mark.parametrize("fail", [None, "[ERROR] something new", "[ERROR] (429) Too Many Requests",
                                  "[ERROR] failed to DecodeSACredentials"])
def test_the_planted_secrets_reach_no_result_log_or_error(op, allowed, caplog, fail):
    caplog.set_level(logging.DEBUG)
    connection = _connect(op)
    with pytest.raises(VaultSourceError) as refused:
        _connect(op, BAD_TOKEN)
    _backend(op).list_items()
    op.set(fail=fail)
    filled, written = _fill_on_page()
    results = [filled, _tool("browser_vault_list"), _save_on_page()]
    assert filled["success"] is (fail is None)
    page = f"page says {SAVED_PASSWORD} {TYPED_PASSWORD} {TOKEN} {BAD_TOKEN}"
    if fail is None:
        assert any(SAVED_PASSWORD in script for script in written)
        assert not [s for s in SECRETS if s in redact_registered_vault_values(page)]
    for text in (json.dumps(results), caplog.text, repr(connection), str(refused.value), repr(refused.value.__cause__)):
        assert not [s for s in SECRETS if s in text]


def test_a_login_is_filled_only_on_its_saved_website(op, allowed):
    from tools import browser_vault_tool

    _connect(op)
    with patch.object(browser_vault_tool, "_current_page_origin", return_value="https://shop.example.com.evil.example"), \
         patch.object(browser_vault_tool, "_pinned_page_session", return_value=nullcontext()):
        assert _tool("browser_vault_fill", "op:shop")["error_type"] == "origin_mismatch"
    assert op.calls("item", "get") == []


def test_a_bots_shell_holds_neither_the_token_nor_a_password(op, allowed):
    from terminal_backends import local

    _connect(op)
    _backend(op).resolve_password("op:shop")
    _save_on_page()
    for env in (local._make_run_env({}), local.build_subprocess_env(scrub_secrets=True), local.hermes_subprocess_env()):
        assert observe_child(env, ["OP_SERVICE_ACCOUNT_TOKEN"]) == {"OP_SERVICE_ACCOUNT_TOKEN": None}
        assert not [s for s in SECRETS if s in json.dumps(dict(env))]
    assert not [s for s in SECRETS if s in json.dumps(dict(os.environ))]
