import asyncio
import json
import logging
import uuid

import pytest

from gateway import auth_prompts
from hermes_cli.web_routers import oauth
from tests.gateway.device_tools_harness import connect_phone, home_of
from tests.gateway.test_auth_prompts import _wait_for

pytest_plugins = ('tests.gateway.device_tools_harness',)


@pytest.fixture(autouse=True)
def clean_registry(monkeypatch):
    for var in ('DEEPSEEK_API_KEY', 'XAI_API_KEY', 'ANTHROPIC_TOKEN', 'ANTHROPIC_API_KEY', 'CLAUDE_CODE_OAUTH_TOKEN'):
        monkeypatch.delenv(var, raising=False)
    yield
    auth_prompts._active.clear()
    auth_prompts._by_id.clear()
    auth_prompts._declined_until.clear()


@pytest.fixture
def canary():
    return f'CANARY-{uuid.uuid4()}'


def _env_text(home):
    path = home / '.env'
    return path.read_text() if path.exists() else ''


def _files_without_env(home):
    return b'\n'.join(p.read_bytes() for p in sorted(home.rglob('*')) if p.is_file() and p.name != '.env')


def _blob(*parts):
    return '\n'.join(p if isinstance(p, str) else json.dumps(p, default=str) for p in parts)


async def _begin(phone, provider):
    reply = await phone.call('auth.begin', {'service': f'provider:{provider}'})
    return reply['result']


async def _submit(phone, request_id, value):
    reply = await phone.call('auth.submit_credential', {'request_id': request_id, 'value': value})
    return reply['result']['outcome'] if 'result' in reply else reply


@pytest.mark.asyncio
async def test_begin_opens_the_masked_key_prompt_and_stores_only_in_the_env(authorities, caplog, capsys, canary):
    caplog.set_level(logging.DEBUG)
    authority = await authorities('home')
    phone = await connect_phone(authority)
    started = await _begin(phone, 'deepseek')
    assert started['outcome'] == 'started'
    await _wait_for(lambda: phone.events('auth.required'))
    event = phone.events('auth.required')[-1]
    assert event['request_id'] == started['request_id'] and event['service'] == 'provider:deepseek'
    assert event['flow'] == 'api_key' and event['reason'] == 'missing' and event['service_name'] == 'Deepseek'
    assert await _submit(phone, event['request_id'], f' {canary}\n') == 'stored'
    await _wait_for(lambda: phone.events('auth.resolved'))
    assert phone.events('auth.resolved')[-1]['outcome'] == 'signed_in'
    home = home_of(authority)
    assert f'DEEPSEEK_API_KEY={canary}' in _env_text(home)
    out = capsys.readouterr()
    assert canary not in _blob(phone.frames, caplog.text, out.out, out.err)
    assert canary.encode() not in _files_without_env(home)


@pytest.mark.asyncio
async def test_replacing_a_key_overwrites_it(authorities, canary):
    authority = await authorities('home')
    phone = await connect_phone(authority)
    old = f'CANARY-{uuid.uuid4()}'
    for value in (old, canary):
        started = await _begin(phone, 'deepseek')
        assert await _submit(phone, started['request_id'], value) == 'stored'
        await _wait_for(lambda: not auth_prompts._active)
    text = _env_text(home_of(authority))
    assert f'DEEPSEEK_API_KEY={canary}' in text and old not in text


@pytest.mark.asyncio
async def test_a_value_that_cannot_be_a_key_fails_and_keeps_the_old_one(authorities, canary):
    authority = await authorities('home')
    phone = await connect_phone(authority)
    first = await _begin(phone, 'deepseek')
    assert await _submit(phone, first['request_id'], canary) == 'stored'
    await _wait_for(lambda: not auth_prompts._active)
    second = await _begin(phone, 'deepseek')
    for bad in ('   ', 'café-key', 'bad\x00key'):
        assert await _submit(phone, second['request_id'], bad) == 'failed'
    assert f'DEEPSEEK_API_KEY={canary}' in _env_text(home_of(authority))
    await phone.call('auth.decline', {'request_id': second['request_id']})


def _slots(home):
    pairs = (line.partition('=') for line in _env_text(home).splitlines())
    return {name: value for name, _, value in pairs if name.startswith('ANTHROPIC_')}


async def _paste(phone, provider, value):
    started = await _begin(phone, provider)
    outcome = await _submit(phone, started['request_id'], value)
    await _wait_for(lambda: not auth_prompts._active)
    return outcome


@pytest.mark.asyncio
async def test_a_pasted_setup_token_goes_to_the_token_slot_and_the_row_is_set(authorities, caplog, capsys, canary):
    caplog.set_level(logging.DEBUG)
    authority = await authorities('home')
    phone = await connect_phone(authority)
    token = f'sk-ant-oat01-{canary}'
    assert await _paste(phone, 'anthropic', token) == 'stored'
    home = home_of(authority)
    assert _slots(home).get('ANTHROPIC_TOKEN') == token and not _slots(home).get('ANTHROPIC_API_KEY')
    from hermes_cli import model_provider_control as control
    from hermes_constants import reset_hermes_home_override, set_hermes_home_override
    scope = set_hermes_home_override(home)
    try:
        assert control.row_for(control.lookup('anthropic')).state == 'set'
    finally:
        reset_hermes_home_override(scope)
    out = capsys.readouterr()
    assert canary not in _blob(phone.frames, caplog.text, out.out, out.err)
    assert canary.encode() not in _files_without_env(home)


@pytest.mark.asyncio
async def test_pasting_an_api_key_after_a_token_replaces_the_token(authorities, canary):
    authority = await authorities('home')
    phone = await connect_phone(authority)
    token = f'sk-ant-oat01-{canary}'
    key = f'sk-ant-api03-{canary}'
    assert await _paste(phone, 'anthropic', token) == 'stored'
    assert await _paste(phone, 'anthropic', key) == 'stored'
    home = home_of(authority)
    assert _slots(home).get('ANTHROPIC_API_KEY') == key and not _slots(home).get('ANTHROPIC_TOKEN')
    assert token not in _env_text(home)


@pytest.mark.asyncio
async def test_a_setup_token_wrapped_by_the_terminal_is_stored_joined_and_resolves(
        authorities, monkeypatch, tmp_path, canary):
    monkeypatch.setattr('pathlib.Path.home', lambda: tmp_path)
    authority = await authorities('home')
    phone = await connect_phone(authority)
    token = f'sk-ant-oat01-{canary}'
    wrapped = f'  Bearer {token[:20]}\n{token[20:40]} \r\n{token[40:]}\n'
    assert await _paste(phone, 'anthropic', wrapped) == 'stored'
    assert _slots(home_of(authority)).get('ANTHROPIC_TOKEN') == token
    from agent.anthropic_credentials import resolve_anthropic_token
    from hermes_constants import reset_hermes_home_override, set_hermes_home_override
    scope = set_hermes_home_override(home_of(authority))
    try:
        assert resolve_anthropic_token() == token
    finally:
        reset_hermes_home_override(scope)


@pytest.mark.asyncio
async def test_a_paste_that_cannot_be_a_credential_leaves_the_env_untouched(authorities, canary):
    authority = await authorities('home')
    phone = await connect_phone(authority)
    assert await _paste(phone, 'anthropic', f'sk-ant-oat01-{canary}') == 'stored'
    before = (home_of(authority) / '.env').read_bytes()
    started = await _begin(phone, 'anthropic')
    assert await _submit(phone, started['request_id'], f'sk-ant-api03-caf\u00e9-{canary}') == 'failed'
    too_long = await auth_prompts.submit_credential(authority, started['request_id'], 'k' * 5000)
    assert too_long is auth_prompts.CredentialOutcome.FAILED
    assert (home_of(authority) / '.env').read_bytes() == before
    await phone.call('auth.decline', {'request_id': started['request_id']})


@pytest.mark.asyncio
async def test_a_store_error_fails_without_echoing_the_secret_and_keeps_the_old_value(
        authorities, monkeypatch, caplog, canary):
    caplog.set_level(logging.DEBUG)
    authority = await authorities('home')
    phone = await connect_phone(authority)
    first = await _begin(phone, 'deepseek')
    assert await _submit(phone, first['request_id'], canary) == 'stored'
    await _wait_for(lambda: not auth_prompts._active)
    from hermes_cli import model_provider_control as control
    fresh = f'CANARY-{uuid.uuid4()}'

    def boom(provider_id, text):
        raise OSError(f'disk full while writing {text}')
    monkeypatch.setattr(control, 'store_pasted_credential', boom)
    second = await _begin(phone, 'deepseek')
    assert await _submit(phone, second['request_id'], fresh) == 'failed'
    assert f'DEEPSEEK_API_KEY={canary}' in _env_text(home_of(authority))
    assert fresh not in _blob(phone.frames, caplog.text) + _env_text(home_of(authority))
    await phone.call('auth.decline', {'request_id': second['request_id']})


@pytest.mark.asyncio
async def test_unsupported_and_unknown_providers_open_no_prompt(authorities):
    authority = await authorities('home')
    phone = await connect_phone(authority)
    for provider in ('bedrock', 'qwen-oauth', 'ghost'):
        result = await _begin(phone, provider)
        assert result['outcome'] == 'unsupported' and result['reason'] and not result.get('request_id')
    assert phone.events('auth.required') == [] and not auth_prompts._active


@pytest.mark.asyncio
async def test_an_invalid_service_is_rejected_by_the_contract(authorities):
    authority = await authorities('home')
    phone = await connect_phone(authority)
    reply = await phone.call('auth.begin', {'service': 'mcp:acme'})
    assert 'error' in reply


@pytest.mark.asyncio
async def test_a_second_begin_reuses_the_open_request(authorities):
    authority = await authorities('home')
    phone = await connect_phone(authority)
    first = await _begin(phone, 'deepseek')
    second = await _begin(phone, 'deepseek')
    assert first['request_id'] == second['request_id'] and len(auth_prompts._by_id) == 1
    await phone.call('auth.decline', {'request_id': first['request_id']})


@pytest.mark.asyncio
async def test_declining_ends_the_request_and_stores_nothing(authorities):
    authority = await authorities('home')
    phone = await connect_phone(authority)
    started = await _begin(phone, 'deepseek')
    await phone.call('auth.decline', {'request_id': started['request_id']})
    await _wait_for(lambda: phone.events('auth.resolved'))
    assert phone.events('auth.resolved')[-1]['outcome'] == 'declined'
    assert 'DEEPSEEK_API_KEY' not in _env_text(home_of(authority))
    again = await _begin(phone, 'deepseek')
    assert again['outcome'] == 'started'
    await phone.call('auth.decline', {'request_id': again['request_id']})


@pytest.mark.asyncio
async def test_another_users_connection_cannot_answer_the_prompt(authorities, caplog, canary):
    caplog.set_level(logging.DEBUG)
    authority = await authorities('home')
    phone = await connect_phone(authority)
    other_authority = await authorities('other')
    stranger = await connect_phone(other_authority, label='iPad')
    started = await _begin(phone, 'deepseek')
    assert await _submit(stranger, started['request_id'], canary) == 'rejected'
    assert canary not in _env_text(home_of(authority)) + _env_text(home_of(other_authority)) + caplog.text
    await phone.call('auth.decline', {'request_id': started['request_id']})


@pytest.mark.asyncio
async def test_account_wide_logins_are_refused_outside_the_main_profile(authorities, monkeypatch):
    authority = await authorities('home')
    phone = await connect_phone(authority)
    monkeypatch.setattr('hermes_constants.profile_name_for_home', lambda home: 'scout')
    result = await _begin(phone, 'nous')
    assert result['outcome'] == 'refused' and 'main profile' in result['reason']
    assert not auth_prompts._active
    assert (await _begin(phone, 'deepseek'))['outcome'] == 'started'


def _fake_device_flow(monkeypatch, sessions):
    async def start(provider_id, profile):
        session = {'status': 'pending', 'provider': provider_id, 'created_at': 0, 'error_message': None}
        sessions['s1'] = session
        oauth._oauth_sessions['s1'] = session
        return {'session_id': 's1', 'flow': 'device_code', 'user_code': 'ABCD-1234',
                'verification_url': 'https://login.example.test/device', 'expires_in': 600, 'poll_interval': 1}
    monkeypatch.setattr(oauth, '_start_device_code_flow', start)
    monkeypatch.setattr('gateway.auth_flows.ProviderDeviceFlow.POLL_SECONDS', 0.02)
    return start


@pytest.mark.asyncio
async def test_a_device_code_provider_shows_the_code_and_signs_in(authorities, monkeypatch):
    sessions = {}
    _fake_device_flow(monkeypatch, sessions)
    authority = await authorities('home')
    phone = await connect_phone(authority)
    assert (await _begin(phone, 'openai-codex'))['outcome'] == 'started'
    await _wait_for(lambda: phone.events('auth.required'))
    event = phone.events('auth.required')[-1]
    assert event['flow'] == 'device_code' and event['user_code'] == 'ABCD-1234'
    assert event['verification_uri'] == 'https://login.example.test/device' and event['expires_in'] == 600
    sessions['s1']['status'] = 'approved'
    await _wait_for(lambda: phone.events('auth.resolved'))
    resolved = phone.events('auth.resolved')[-1]
    assert resolved['outcome'] == 'signed_in' and resolved.get('reason') is None


@pytest.mark.asyncio
async def test_codex_code_request_failure_returns_an_error_and_allows_retry(authorities, monkeypatch):
    async def no_code(provider_id, profile):
        raise TimeoutError('device code endpoint did not respond')

    monkeypatch.setattr(oauth, '_start_device_code_flow', no_code)
    authority = await authorities('home')
    phone = await connect_phone(authority)

    failed = await _begin(phone, 'openai-codex')

    assert failed['outcome'] == 'unavailable'
    assert failed.get('request_id') is None
    assert not phone.events('auth.required')

    _fake_device_flow(monkeypatch, {})
    retried = await _begin(phone, 'openai-codex')
    assert retried['outcome'] == 'started'
    event = phone.events('auth.required')[-1]
    assert (event['request_id'], event['user_code']) == (retried['request_id'], 'ABCD-1234')
    await phone.call('auth.decline', {'request_id': retried['request_id']})


@pytest.mark.asyncio
async def test_overlapping_codex_sign_ins_do_not_publish_a_prompt_without_a_code(authorities, monkeypatch):
    issue_code = _fake_device_flow(monkeypatch, {})
    requested = asyncio.Event()
    release = asyncio.Event()

    async def delayed_code(provider_id, profile):
        requested.set()
        await release.wait()
        return await issue_code(provider_id, profile)

    monkeypatch.setattr(oauth, '_start_device_code_flow', delayed_code)
    authority = await authorities('home')
    mac = await connect_phone(authority, label='Mac', kind='mac')
    phone = await connect_phone(authority)
    first = asyncio.create_task(_begin(mac, 'openai-codex'))
    await asyncio.wait_for(requested.wait(), timeout=5)
    second = asyncio.create_task(_begin(phone, 'openai-codex'))
    await asyncio.sleep(0)
    release.set()

    left, right = await asyncio.wait_for(asyncio.gather(first, second), timeout=5)
    assert left == right and left['outcome'] == 'started'
    await mac.call('auth.decline', {'request_id': left['request_id']})
    for client in (mac, phone):
        events = client.events('auth.required')
        assert events and {event.get('user_code') for event in events} == {'ABCD-1234'}


@pytest.mark.asyncio
@pytest.mark.parametrize('status,words', [('denied', 'declined'), ('expired', 'expired')])
async def test_a_failed_device_code_sign_in_explains_why(authorities, monkeypatch, status, words):
    sessions = {}
    _fake_device_flow(monkeypatch, sessions)
    authority = await authorities('home')
    phone = await connect_phone(authority)
    await _begin(phone, 'openai-codex')
    await _wait_for(lambda: phone.events('auth.required'))
    sessions['s1']['status'] = status
    await _wait_for(lambda: phone.events('auth.resolved'))
    resolved = phone.events('auth.resolved')[-1]
    assert resolved['outcome'] == 'failed' and words in resolved['reason']


@pytest.mark.asyncio
async def test_the_codex_device_flow_gets_the_lifetime_its_provider_reports(monkeypatch, tmp_path):
    from gateway import auth_flows

    async def start(provider_id, profile):
        return {'session_id': 's1', 'flow': 'device_code', 'user_code': 'ABCD-1234',
                'verification_url': 'https://login.example.test/device', 'expires_in': 900, 'poll_interval': 1}
    monkeypatch.setattr(oauth, '_start_device_code_flow', start)
    flow = auth_flows.ProviderDeviceFlow(tmp_path, 'openai-codex')
    assert auth_prompts.signin_deadline(flow) == auth_prompts.SIGNIN_TIMEOUT_SECONDS
    await flow.begin()
    assert auth_prompts.signin_deadline(flow) == 900.0


@pytest.mark.asyncio
async def test_a_provider_error_is_shown_redacted(authorities, monkeypatch, canary):
    sessions = {}
    _fake_device_flow(monkeypatch, sessions)
    authority = await authorities('home')
    phone = await connect_phone(authority)
    await _begin(phone, 'openai-codex')
    await _wait_for(lambda: phone.events('auth.required'))
    sessions['s1'].update(status='error', error_message=f'Provider said no. Authorization: Bearer sk-{canary}')
    await _wait_for(lambda: phone.events('auth.resolved'))
    resolved = phone.events('auth.resolved')[-1]
    assert resolved['outcome'] == 'failed' and 'Provider said no' in resolved['reason']
    assert canary not in resolved['reason']


@pytest.mark.asyncio
async def test_declining_a_device_code_sign_in_cancels_the_session(authorities, monkeypatch):
    sessions = {}
    _fake_device_flow(monkeypatch, sessions)
    authority = await authorities('home')
    phone = await connect_phone(authority)
    started = await _begin(phone, 'openai-codex')
    await _wait_for(lambda: phone.events('auth.required'))
    await phone.call('auth.decline', {'request_id': started['request_id']})
    await _wait_for(lambda: sessions['s1'].get('cancelled'))
    assert 's1' not in oauth._oauth_sessions


@pytest.mark.asyncio
async def test_an_empty_or_oversized_value_is_refused_by_the_contract(authorities, canary):
    authority = await authorities('home')
    phone = await connect_phone(authority)
    started = await _begin(phone, 'deepseek')
    for bad in ('', 'x' * 5000):
        assert 'error' in await _submit(phone, started['request_id'], bad)
    assert 'DEEPSEEK_API_KEY' not in _env_text(home_of(authority))
    await phone.call('auth.decline', {'request_id': started['request_id']})


def test_swift_decodes_every_wire_value_of_the_contract():
    from pathlib import Path
    from tui_gateway.contracts import model_providers as wire
    from tui_gateway.contracts.canonical_auth import AuthBeginOutcome
    swift = (Path(__file__).resolve().parents[2]
             / 'apps/apple/Packages/PalKit/Sources/PalBotProfile/ModelProviders.swift').read_text()
    values = {item.value for enum in (wire.ModelProviderKind, wire.ModelProviderState, wire.ModelProviderScope,
                                      wire.ModelProviderRemoveOutcome, wire.ModelProviderBaseUrlOutcome)
              for item in enum}
    values |= {item.value for item in AuthBeginOutcome if item.value != 'unavailable'}
    missing = {value for value in values - {'failed'} if f'"{value}"' not in swift}
    assert not missing, missing
