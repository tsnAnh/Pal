"""Secure ask-forms through the real tool, the real session authority and the real Vault.

The bot's ``secure_form`` tool opens a form on the owner's session; ``form.submit`` writes the owner's values to
the Hermes Vault and hands the bot handles. A sentinel per value proves none of them reaches an event, a log line,
a tool result, an exception, the pending state or a resume snapshot.
"""
import asyncio
import json
import logging
from types import SimpleNamespace

import pytest

from agent.vault_store import VaultError, VaultStore, get_vault_store
from gateway.session_authority import LiveSession, SessionAuthority, admission_row
from gateway.session_contract import SessionActor, SessionRef
from gateway.session_secure_form import SecureFormStore
from gateway.session_secure_form_methods import callback_for, form_cancel, form_submit
from persistence.core.errors import AuthorityRefusal
from tests.fixtures.storage_seed import seed_session
from tests.gateway.fixtures.storage_handles import close_storage_handles, storage_handle
from tests.waiting import async_wait_until
from tools.secure_form_spec import FORM_TTL_S, parse_spec
from tools.secure_form_tool import secure_form_tool

pytestmark = pytest.mark.asyncio

API_VALUE, HOOK_VALUE, NICK_VALUE = "SENT-api-7f31c9d2", "SENT-hook-b82e60a4", "plain-nick-31"
EMAIL_VALUE, PASSWORD_VALUE, OTP_VALUE, PIN_VALUE = "owner-SENT-1c@example.com", "SENT-pw-5d90e7", "JBSWY3DPEHPK3PXP", "SENT-pin-48"
ALL_SENTINELS = (API_VALUE, HOOK_VALUE, NICK_VALUE, EMAIL_VALUE, PASSWORD_VALUE, OTP_VALUE, PIN_VALUE)

SECRET_ARGS = {"kind": "secret", "title": "Service keys", "purpose": "To call the weather service", "fields": [
    {"id": "api", "label": "Weather API key"}, {"id": "hook", "label": "Webhook secret"},
    {"id": "nick", "label": "Nickname", "secret": False, "optional": True}]}
CREDENTIAL_ARGS = {"kind": "credential", "title": "Sign in to the shop", "site": "https://shop.example.com/login", "fields": [
    {"id": "email", "label": "Email", "secret": False, "role": "email"},
    {"id": "pw", "label": "Password", "role": "password"},
    {"id": "otp", "label": "Authenticator seed", "role": "otp_secret", "optional": True},
    {"id": "pin", "label": "Shop PIN"}]}
CREDENTIAL_VALUES = {"email": EMAIL_VALUE, "pw": PASSWORD_VALUE, "otp": OTP_VALUE, "pin": PIN_VALUE}


_STORES = []


@pytest.fixture(autouse=True)
def _release_waiting_agent_threads():
    yield
    for store in _STORES:
        store.clock = lambda: float("inf")
    _STORES.clear()


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


async def open_desk(tmp_path, *, subscribe=True, capabilities=("session:read", "session:respond")):
    store = storage_handle(tmp_path / "state")
    seed_session(store, "s", "test")
    epoch = store.runtime.begin_epoch(instance_id="forms")
    store.admissions.admit(epoch=epoch, principal_id="owner", session_id="s", request_id="first", payload={"text": "hi"})
    row = admission_row(store.admissions.claim(epoch=epoch, session_id="s"))
    authority = SessionAuthority(SimpleNamespace(_draining=False), profile_id="p", instance_id="forms", epoch=epoch,
                                 persistence=store)
    live = authority.sessions["s"] = LiveSession(None, "route")
    clock = Clock()
    forms = live.controls.forms = SecureFormStore(live.event_stream, clock=clock, wall=lambda: 5_000_000 + clock.now, poll_s=0.01)
    _STORES.append(forms)
    actor = SessionActor("owner", "p", frozenset(capabilities), "phone")
    ref = SessionRef("p", "s")
    if subscribe:
        await authority.attach(actor, ref)
    frames = []
    live.event_stream.observers.add(frames.append)
    runner = SimpleNamespace(_approval_owner=(authority, "s", row["generation"]))
    return SimpleNamespace(authority=authority, live=live, forms=forms, clock=clock, actor=actor, ref=ref, frames=frames,
                           generation=row["generation"], callback=callback_for(runner),
                           connection=SimpleNamespace(authority=authority, actor=actor))


async def ask(desk, args):
    task = asyncio.create_task(asyncio.to_thread(secure_form_tool, args, desk.callback))
    await async_wait_until(lambda: desk.forms.pending or task.done(), what="the form to open")
    assert desk.forms.pending, task.result() if task.done() else ""
    return task, next(iter(desk.forms.pending))


def submit(desk, prompt_id, values, *, generation=None, actor=None):
    connection = desk.connection if actor is None else SimpleNamespace(authority=desk.authority, actor=actor)
    return form_submit(connection, desk.ref, {"session_id": "s", "prompt_id": prompt_id, "values": values,
                                              "execution_generation": desk.generation if generation is None else generation})


def cancel(desk, prompt_id):
    return form_cancel(desk.connection, desk.ref, {"session_id": "s", "prompt_id": prompt_id,
                                                   "execution_generation": desk.generation})


def vault_items():
    return get_vault_store().list_items()


def assert_no_sentinel(label, *blobs):
    for blob in blobs:
        text = blob if isinstance(blob, str) else json.dumps(blob, default=repr)
        for value in ALL_SENTINELS:
            assert value not in text, f"{value} leaked into {label}"


async def test_secret_form_end_to_end(tmp_path):
    desk = await open_desk(tmp_path)
    task, form_id = await ask(desk, SECRET_ARGS)
    card = next(frame["params"]["payload"] for frame in desk.frames if frame["params"]["type"] == "form.request")
    assert card["kind"] == "form" and card["prompt_id"] == form_id and card["execution_generation"] == desk.generation
    assert card["form_kind"] == "secret" and card["timeout_s"] == FORM_TTL_S and card["expires_at"] == 5_000_000 + 1000 + FORM_TTL_S
    assert [field["id"] for field in card["fields"]] == ["api", "hook", "nick"]
    values = {"api": API_VALUE, "hook": HOOK_VALUE, "nick": NICK_VALUE}
    reply = await submit(desk, form_id, values)
    assert reply["status"] == "submitted" and set(reply["handles"]) == {"api", "hook", "nick"}
    result = json.loads(await task)
    assert result["status"] == "submitted" and result["handles"] == reply["handles"]
    vault = get_vault_store()
    assert {vault.resolve_secret(handle)["api_key"] for handle in result["handles"].values()} == {API_VALUE, HOOK_VALUE, NICK_VALUE}
    labels = {meta.id: meta.label for meta in vault_items()}
    assert labels[result["handles"]["api"]] == "Weather API key" and labels[result["handles"]["hook"]] == "Webhook secret"
    assert_no_sentinel("the tool result", result)
    assert desk.forms.pending == {}


async def test_an_optional_field_left_empty_is_not_stored(tmp_path):
    desk = await open_desk(tmp_path)
    task, form_id = await ask(desk, SECRET_ARGS)
    reply = await submit(desk, form_id, {"api": API_VALUE, "hook": HOOK_VALUE, "nick": "   "})
    assert reply["status"] == "submitted" and set(reply["handles"]) == {"api", "hook"}
    assert len(vault_items()) == 2
    await task


async def test_credential_form_stores_one_login_and_one_key_per_other_field(tmp_path):
    desk = await open_desk(tmp_path)
    task, form_id = await ask(desk, CREDENTIAL_ARGS)
    assert (await submit(desk, form_id, CREDENTIAL_VALUES))["status"] == "submitted"
    result = json.loads(await task)
    handles = result["handles"]
    assert handles["email"] == handles["pw"] == handles["otp"] != handles["pin"]
    login = next(meta for meta in vault_items() if meta.id == handles["pw"])
    assert (login.kind, login.origin, login.identifier_type, login.identifier) == (
        "login", "https://shop.example.com", "email", EMAIL_VALUE)
    stored = get_vault_store().resolve_secret(handles["pw"])
    assert stored["password"] == PASSWORD_VALUE and stored["otp_secret"] == OTP_VALUE
    assert get_vault_store().resolve_secret(handles["pin"]) == {"api_key": PIN_VALUE}
    assert len(vault_items()) == 2
    for value in (PASSWORD_VALUE, PIN_VALUE, OTP_VALUE):
        assert value not in json.dumps(result)


async def test_a_credential_form_redacts_its_secrets_but_not_the_identifier_type_word(tmp_path):
    from agent.redact_vault_values import redact_registered_vault_values
    desk = await open_desk(tmp_path)
    task, form_id = await ask(desk, CREDENTIAL_ARGS)
    await submit(desk, form_id, CREDENTIAL_VALUES)
    await task
    assert redact_registered_vault_values('{"email": "h"}') == '{"email": "h"}'
    assert PASSWORD_VALUE not in redact_registered_vault_values(f"x {PASSWORD_VALUE} y")


async def test_takeover_form_hands_back_with_no_values_and_stores_nothing(tmp_path):
    desk = await open_desk(tmp_path)
    task, form_id = await ask(desk, {"kind": "takeover", "title": "Solve the captcha", "steps": ["Tick the box", "Tap Done"]})
    assert (await submit(desk, form_id, {"x": PIN_VALUE}))["status"] == "failed"
    assert (await submit(desk, form_id, {}))["status"] == "submitted"
    assert json.loads(await task) == {"status": "submitted", "form_id": form_id, "handles": {}}
    assert vault_items() == []


async def test_connector_form_stores_the_key_the_catalog_asks_for(tmp_path):
    desk = await open_desk(tmp_path)
    task, form_id = await ask(desk, {"kind": "connector", "title": "Connect GitHub", "service": "github"})
    card = next(frame["params"]["payload"] for frame in desk.frames if frame["params"]["type"] == "form.request")
    assert card["service"] == "github" and [field["id"] for field in card["fields"]] == ["MCP_GITHUB_API_KEY"]
    assert (await submit(desk, form_id, {"MCP_GITHUB_API_KEY": API_VALUE}))["status"] == "submitted"
    result = json.loads(await task)
    handle = result["handles"]["MCP_GITHUB_API_KEY"]
    assert get_vault_store().resolve_secret(handle) == {"api_key": API_VALUE}
    assert next(meta for meta in vault_items() if meta.id == handle).label.startswith("Github ")
    assert API_VALUE not in json.dumps(result)


async def test_connector_without_key_fields_is_an_offer_the_owner_accepts_or_declines(tmp_path):
    desk = await open_desk(tmp_path)
    task, form_id = await ask(desk, {"kind": "connector", "title": "Connect Linear", "service": "linear"})
    assert (await submit(desk, form_id, {}))["status"] == "submitted"
    assert json.loads(await task)["handles"] == {} and vault_items() == []
    task, form_id = await ask(desk, {"kind": "connector", "title": "Connect Linear", "service": "linear"})
    assert (await cancel(desk, form_id))["status"] == "cancelled"
    assert json.loads(await task)["status"] == "cancelled"


async def test_a_form_is_submittable_at_29_59_and_expired_at_exactly_30_minutes(tmp_path):
    desk = await open_desk(tmp_path)
    task, form_id = await ask(desk, SECRET_ARGS)
    desk.clock.now += FORM_TTL_S - 1
    assert desk.forms.snapshot("s", desk.generation)
    reply = await submit(desk, form_id, {"api": API_VALUE, "hook": HOOK_VALUE})
    assert reply["status"] == "submitted"
    await task

    second_task, second_id = await ask(desk, SECRET_ARGS)
    before = len(vault_items())
    desk.clock.now += FORM_TTL_S
    result = json.loads(await second_task)
    assert result["status"] == "expired" and "30 minutes" in result["message"] and result["handles"] == {}
    late = await submit(desk, second_id, {"api": PASSWORD_VALUE, "hook": PIN_VALUE})
    assert late == {"status": "expired"}
    assert len(vault_items()) == before
    assert desk.forms.pending == {}
    settled = [f["params"]["payload"] for f in desk.frames if f["params"]["type"] == "form.settled"]
    assert [payload["status"] for payload in settled] == ["submitted", "expired"]


async def test_a_submit_that_arrives_at_the_deadline_before_the_waiter_notices_is_still_expired(tmp_path):
    desk = await open_desk(tmp_path)
    desk.forms.poll_s = 3600
    task, form_id = await ask(desk, SECRET_ARGS)
    desk.clock.now += FORM_TTL_S
    assert await submit(desk, form_id, {"api": API_VALUE, "hook": HOOK_VALUE}) == {"status": "expired"}
    assert vault_items() == []
    desk.forms.poll_s = 0.01
    assert json.loads(await task)["status"] == "expired"


async def test_cancel_tells_the_bot_and_stores_nothing(tmp_path):
    desk = await open_desk(tmp_path)
    task, form_id = await ask(desk, SECRET_ARGS)
    assert await cancel(desk, form_id) == {"status": "cancelled"}
    result = json.loads(await task)
    assert result["status"] == "cancelled" and result["handles"] == {} and "Do not ask again" in result["message"]
    assert vault_items() == []
    assert await cancel(desk, form_id) == {"status": "already_resolved"}
    assert await submit(desk, form_id, {"api": API_VALUE, "hook": HOOK_VALUE}) == {"status": "already_resolved"}
    assert vault_items() == []


async def test_a_stopped_turn_withdraws_its_form(tmp_path):
    desk = await open_desk(tmp_path)
    flag = {"stop": False}
    entry = desk.forms.register("s", desk.generation, parse_spec(SECRET_ARGS))
    task = asyncio.create_task(asyncio.to_thread(desk.forms.wait, entry, lambda: flag["stop"]))
    await async_wait_until(lambda: desk.forms.pending, what="the form to open")
    flag["stop"] = True
    assert (await task)["status"] == "cancelled" and desk.forms.pending == {}


async def test_finite_and_ownerless_turns_cancel_at_once_without_a_form(tmp_path):
    from gateway.session_finite import finite_turn_scope
    desk = await open_desk(tmp_path)
    with finite_turn_scope(True):
        finite = json.loads(await asyncio.to_thread(secure_form_tool, SECRET_ARGS, desk.callback))
    ownerless = json.loads(secure_form_tool(SECRET_ARGS, callback_for(SimpleNamespace(_approval_owner=None))))
    for result in (finite, ownerless):
        assert result["status"] == "cancelled" and result["handles"] == {} and "nothing was asked" in result["message"]
    assert desk.forms.pending == {} and desk.frames == []


async def test_the_fences_refuse_without_writing(tmp_path):
    desk = await open_desk(tmp_path)
    task, form_id = await ask(desk, SECRET_ARGS)
    values = {"api": API_VALUE, "hook": HOOK_VALUE}
    outsider = SessionActor("owner", "p", frozenset({"session:read", "session:respond"}), "other-transport")
    for reason, kwargs in (("stale_generation", {"generation": desk.generation + 1}),
                           ("permission_denied", {"actor": outsider}),
                           ("permission_denied", {"actor": SessionActor("owner", "p", frozenset({"session:read"}), "phone")}),
                           ("profile_mismatch", {"actor": SessionActor("owner", "other", frozenset({"session:respond"}), "phone")})):
        with pytest.raises(AuthorityRefusal) as refused:
            await submit(desk, form_id, values, **kwargs)
        assert refused.value.reason == reason
        assert API_VALUE not in str(refused.value) + repr(refused.value)
    assert await submit(desk, "no-such-form", values) == {"status": "already_resolved"}
    assert vault_items() == [] and form_id in desk.forms.pending
    assert (await submit(desk, form_id, values))["status"] == "submitted"
    assert await submit(desk, form_id, values) == {"status": "already_resolved"}
    assert len(vault_items()) == 2
    await task


async def test_a_viewer_that_never_attached_cannot_answer(tmp_path):
    desk = await open_desk(tmp_path, subscribe=False)
    task, form_id = await ask(desk, SECRET_ARGS)
    with pytest.raises(AuthorityRefusal) as refused:
        await submit(desk, form_id, {"api": API_VALUE, "hook": HOOK_VALUE})
    assert refused.value.reason == "permission_denied" and vault_items() == []
    await cancel_task(desk, task, form_id)


async def cancel_task(desk, task, form_id):
    desk.forms.cancel("s", desk.generation, form_id)
    await task


async def test_two_concurrent_submits_write_once(tmp_path):
    desk = await open_desk(tmp_path)
    task, form_id = await ask(desk, SECRET_ARGS)
    values = {"api": API_VALUE, "hook": HOOK_VALUE}
    first, second = await asyncio.gather(submit(desk, form_id, values), submit(desk, form_id, values))
    assert sorted([first["status"], second["status"]]) == ["already_resolved", "submitted"]
    assert len(vault_items()) == 2
    await task


async def test_a_form_of_a_finished_turn_disappears_from_a_resume(tmp_path):
    desk = await open_desk(tmp_path)
    task, form_id = await ask(desk, SECRET_ARGS)
    assert [prompt["prompt_id"] for prompt in desk.forms.snapshot("s", desk.generation)] == [form_id]
    assert desk.forms.snapshot("s", desk.generation + 1) == ()
    assert json.loads(await task)["status"] == "cancelled"
    assert await submit(desk, form_id, {"api": API_VALUE, "hook": HOOK_VALUE}) == {"status": "already_resolved"}
    assert vault_items() == []


async def test_missing_required_values_and_vault_failures_keep_the_form_open(tmp_path, monkeypatch):
    desk = await open_desk(tmp_path)
    task, form_id = await ask(desk, SECRET_ARGS)
    assert (await submit(desk, form_id, {"api": API_VALUE}))["status"] == "failed"
    assert (await submit(desk, form_id, {"api": API_VALUE, "hook": HOOK_VALUE, "extra": NICK_VALUE}))["status"] == "failed"
    original = VaultStore.add_item
    calls = []

    def flaky(self, kind, label, secret, origin=None):
        calls.append(label)
        if len(calls) == 2:
            raise VaultError(f"cannot store {secret}")
        return original(self, kind, label, secret, origin)

    monkeypatch.setattr(VaultStore, "add_item", flaky)
    assert (await submit(desk, form_id, {"api": API_VALUE, "hook": HOOK_VALUE}))["status"] == "failed"
    assert vault_items() == [] and form_id in desk.forms.pending
    monkeypatch.setattr(VaultStore, "add_item", original)
    assert (await submit(desk, form_id, {"api": API_VALUE, "hook": HOOK_VALUE}))["status"] == "submitted"
    await task


async def test_no_submitted_value_reaches_any_event_log_result_exception_or_state(tmp_path, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    desk = await open_desk(tmp_path)
    errors = []
    results = []

    async def attempt(args, values, *, vault_fails=False):
        task, form_id = await ask(desk, args)
        if vault_fails:
            monkeypatch.setattr(VaultStore, "add_item", lambda self, *a, **k: (_ for _ in ()).throw(
                VaultError(f"boom {a} {k} {values}")))
        try:
            reply = await submit(desk, form_id, values)
        except Exception as exc:
            errors.append(exc)
            reply = {}
        results.append(reply)
        monkeypatch.undo()
        if form_id in desk.forms.pending:
            if not vault_fails and reply.get("status") != "failed":
                pytest.fail("a form stayed open after a successful submit")
            desk.forms.cancel("s", desk.generation, form_id)
        results.append(await task)

    await attempt(SECRET_ARGS, {"api": API_VALUE, "hook": HOOK_VALUE, "nick": NICK_VALUE})
    await attempt(CREDENTIAL_ARGS, CREDENTIAL_VALUES)
    await attempt(SECRET_ARGS, {"api": API_VALUE, "hook": HOOK_VALUE, "nick": NICK_VALUE}, vault_fails=True)
    await attempt(SECRET_ARGS, {"api": API_VALUE, "unknown": HOOK_VALUE})
    expired_task, expired_id = await ask(desk, SECRET_ARGS)
    desk.clock.now += FORM_TTL_S
    results.append(await expired_task)
    results.append(await submit(desk, expired_id, {"api": API_VALUE, "hook": HOOK_VALUE}))

    from tui_gateway.contracts.registry import CANONICAL_METHODS, check_params_accepted, canonical_param_problems
    contract = CANONICAL_METHODS["form.submit"]
    for bad in ({"api": {"nested": API_VALUE}}, {"api": [HOOK_VALUE]}, {"api": 12345, "hook": HOOK_VALUE}):
        params = {"session_id": "s", "execution_generation": desk.generation, "prompt_id": "x", "values": bad}
        for check in (contract.params.model_validate, lambda p: check_params_accepted(contract, p),
                      lambda p: canonical_param_problems(contract, p)):
            try:
                check(params)
            except Exception as exc:
                errors.append(exc)
    assert errors, "the validation path must have been exercised"

    replay = desk.live.event_stream.since(desk.live.event_stream.epoch, 0)
    snapshot = desk.live.controls.snapshot("s", desk.generation), desk.forms.snapshot("s", desk.generation)
    state = (desk.forms.pending, desk.forms.settled, [vars(entry) for entry in desk.forms.pending.values()])
    assert_no_sentinel("the published event stream", desk.frames)
    assert_no_sentinel("the replay journal", replay)
    assert_no_sentinel("the logs at DEBUG", caplog.text, [record.getMessage() for record in caplog.records],
                       [repr(record.args) for record in caplog.records], [repr(record.exc_info) for record in caplog.records])
    assert_no_sentinel("the tool results and replies", results)
    assert_no_sentinel("an exception", [str(exc) + repr(exc) for exc in errors])
    assert_no_sentinel("the pending store state", state)
    assert_no_sentinel("the session snapshot", snapshot)
    assert any(frame["params"]["type"] == "form.settled" for frame in desk.frames)


async def test_the_leak_check_can_fail(tmp_path):
    desk = await open_desk(tmp_path)
    desk.live.event_stream.publish("s", {"prompt_id": "x", "status": "submitted", "values": {"api": API_VALUE}},
                                   event_type="form.settled")
    with pytest.raises(AssertionError, match="leaked"):
        assert_no_sentinel("the published event stream", desk.frames)


async def test_a_vault_that_fails_after_the_first_write_leaves_nothing_behind(tmp_path, monkeypatch):
    desk = await open_desk(tmp_path)
    task, form_id = await ask(desk, SECRET_ARGS)
    original = VaultStore.add_item
    seen = []

    def second_fails(self, kind, label, secret, origin=None):
        seen.append(label)
        if len(seen) == 2:
            raise VaultError("disk full")
        return original(self, kind, label, secret, origin)

    monkeypatch.setattr(VaultStore, "add_item", second_fails)
    assert (await submit(desk, form_id, {"api": API_VALUE, "hook": HOOK_VALUE}))["status"] == "failed"
    monkeypatch.setattr(VaultStore, "add_item", original)
    assert vault_items() == []
    await cancel_task(desk, task, form_id)



async def test_the_owner_socket_serves_form_submit_and_cancel_and_replays_an_open_form_on_resume(tmp_path, monkeypatch, caplog):
    from gateway.session_authority import authority_persistence
    from gateway.session_controls import AuthorityConnection
    from tests.gateway.devices_harness import call, make_authority
    from tui_gateway.contracts.canonical_forms import CanonicalPendingForm

    caplog.set_level(logging.DEBUG)
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    authority = await make_authority(tmp_path)
    store = authority_persistence(authority)
    store.admissions.admit(epoch=authority.epoch, principal_id="owner", session_id="s", request_id="first", payload={"text": "hi"})
    generation = store.admissions.claim(epoch=authority.epoch, session_id="s").generation
    wire = []
    peer = SimpleNamespace(desktop_local=False, closed=False, close=lambda: None, write=lambda frame: wire.append(frame) or True)
    phone = AuthorityConnection(authority, peer, {"user_id": "owner"})
    live = authority.sessions["s"]
    live.controls.forms = SecureFormStore(live.event_stream, poll_s=0.01)
    task = None
    try:
        described = await call(phone, "runtime.describe")
        assert "secure-form-v1" in described["result"]["capabilities"]
        resumed = await call(phone, "session.resume", {"session_id": "s"}, rid=2)
        assert resumed["result"]["prompts"] == []
        runner = SimpleNamespace(_approval_owner=(authority, "s", generation))
        task = asyncio.create_task(asyncio.to_thread(secure_form_tool, SECRET_ARGS, callback_for(runner)))
        await async_wait_until(lambda: live.controls.forms.pending, what="the form to open")
        form_id = next(iter(live.controls.forms.pending))
        resumed = await call(phone, "session.resume", {"session_id": "s"}, rid=3)
        [replayed] = resumed["result"]["prompts"]
        CanonicalPendingForm.model_validate(replayed)
        assert replayed["prompt_id"] == form_id and replayed["fields"][0]["label"] == "Weather API key"
        params = {"session_id": "s", "execution_generation": generation, "prompt_id": form_id}
        refused = await call(phone, "form.submit", {**params, "values": {"api": API_VALUE}, "x": 1}, rid=4)
        assert "error" in refused and refused["error"]["message"] == "invalid_params"
        stale = await call(phone, "form.submit", {**params, "execution_generation": generation + 1,
                                                  "values": {"api": API_VALUE, "hook": HOOK_VALUE}}, rid=5)
        assert stale["error"]["message"] == "stale_generation" and vault_items() == []
        answered = await call(phone, "form.submit", {**params, "values": {"api": API_VALUE, "hook": HOOK_VALUE}}, rid=6)
        assert answered["result"]["status"] == "submitted" and set(answered["result"]["handles"]) == {"api", "hook"}
        assert json.loads(await task)["status"] == "submitted"
        again = await call(phone, "form.submit", {**params, "values": {"api": API_VALUE, "hook": HOOK_VALUE}}, rid=7)
        assert again["result"] == {"status": "already_resolved"}
        gone = await call(phone, "form.cancel", params, rid=8)
        assert gone["result"] == {"status": "already_resolved"}
        resumed = await call(phone, "session.resume", {"session_id": "s"}, rid=9)
        assert resumed["result"]["prompts"] == []
        assert_no_sentinel("the dispatcher answers, the socket and the logs", caplog.text, wire,
                           [refused, stale, answered, again, gone, resumed])
    finally:
        live.controls.forms.clock = lambda: float("inf")
        if task is not None:
            await asyncio.gather(task, return_exceptions=True)
        await phone.close()
