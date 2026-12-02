"""``asr.*``: speech-to-text through the bot's ChatGPT sign-in, with a fake transport for ChatGPT's endpoints."""

from __future__ import annotations

import base64
import io
import json
import logging
import time
import wave

import httpx
import pytest

from hermes_cli import auth_codex
from tui_gateway import codex_asr, server
from tui_gateway.contracts import METHODS

ACCOUNT = "acct-canary-1"
REFRESH = "refresh-canary-0123456789"
NEW_REFRESH = "refresh-canary-rotated-9876"
NEW_ACCESS_MARK = "fresh"
DEVICE_AUTH_ID = "device-auth-canary-id"


def jwt(marker: str, *, expires_in: float = 3600) -> str:
    def part(data: dict) -> str:
        return base64.urlsafe_b64encode(json.dumps(data).encode()).decode().rstrip("=")
    claims = {"exp": time.time() + expires_in, "marker": marker, "https://api.openai.com/auth": {"chatgpt_account_id": ACCOUNT}}
    return f"{part({'alg': 'none'})}.{part(claims)}.sig"


def audio(content_type="audio/mp4", size=2048):
    return {"audio_base64": base64.b64encode(b"\x00\x01" * (size // 2)).decode(), "content_type": content_type}


def wav_clip(seconds: float, rate: int = 8000) -> dict:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(1)
        writer.setframerate(rate)
        writer.writeframes(b"\x80" * int(rate * seconds))
    return {"audio_base64": base64.b64encode(buffer.getvalue()).decode(), "content_type": "audio/wav"}


class ChatGpt:
    """Stands in for chatgpt.com and auth.openai.com behind the Codex HTTP client."""

    def __init__(self):
        self.requests: list[httpx.Request] = []
        self.transcribe_replies: list = []
        self.refresh_reply = (200, {"access_token": jwt(NEW_ACCESS_MARK), "refresh_token": NEW_REFRESH})
        self.device_polls: list[int] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        if path == "/backend-api/transcribe":
            reply = self.transcribe_replies.pop(0) if self.transcribe_replies else (200, {"text": " hello world "})
            if isinstance(reply, Exception):
                raise reply
            return httpx.Response(reply[0], json=reply[1])
        if path == "/oauth/token":
            form = dict(httpx.QueryParams(request.content.decode()))
            if form["grant_type"] == "refresh_token":
                return httpx.Response(self.refresh_reply[0], json=self.refresh_reply[1])
            return httpx.Response(200, json={"access_token": jwt("signed-in"), "refresh_token": REFRESH})
        if path == "/api/accounts/deviceauth/usercode":
            return httpx.Response(200, json={"device_auth_id": DEVICE_AUTH_ID, "user_code": "ABCD-1234", "interval": "5"})
        if path == "/api/accounts/deviceauth/token":
            status = self.device_polls.pop(0) if self.device_polls else 200
            return httpx.Response(status, json={"authorization_code": "code-canary", "code_verifier": "verifier-canary"} if status == 200 else {})
        raise AssertionError(f"unexpected request {request.url}")

    def of(self, path: str) -> list[httpx.Request]:
        return [r for r in self.requests if r.url.path == path]


@pytest.fixture
def chatgpt(monkeypatch, tmp_path):
    fake = ChatGpt()
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "no-codex-cli"))
    monkeypatch.setattr(auth_codex, "_codex_http_client", lambda **kw: httpx.Client(transport=httpx.MockTransport(fake.handle), **kw))
    monkeypatch.setattr(auth_codex.time, "sleep", lambda s: None)
    return fake


def sign_in_with(access: str, refresh: str = REFRESH):
    auth_codex._save_codex_tokens({"access_token": access, "refresh_token": refresh})


def call(method, params=None):
    response = server.handle_request({"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}})
    if "result" in response:
        METHODS[method].result.model_validate(response["result"])
    return response


def error_data(response):
    assert response["error"]["code"] == 5330
    return response["error"]["data"]


def no_canary(*values):
    text = json.dumps(values, default=str)
    for secret in (REFRESH, NEW_REFRESH, "code-canary", "verifier-canary"):
        assert secret not in text
    assert "eyJ" not in text


def test_signed_in_clip_is_uploaded_with_the_chatgpt_login_and_returns_text(chatgpt, caplog):
    caplog.set_level(logging.DEBUG)
    access = jwt("live")
    sign_in_with(access)
    response = call("asr.transcribe", {**audio(), "language": "vi"})
    assert response["result"] == {"text": "hello world"}
    (sent,) = chatgpt.of("/backend-api/transcribe")
    assert str(sent.url) == "https://chatgpt.com/backend-api/transcribe"
    assert sent.headers["authorization"] == f"Bearer {access}"
    assert sent.headers["ChatGPT-Account-ID"] == ACCOUNT
    body = sent.content
    assert b'name="file"; filename="audio.m4a"' in body and b"Content-Type: audio/mp4" in body
    assert b'name="language"' in body and b"vi" in body
    no_canary(response, caplog.text)
    assert access not in caplog.text


def test_not_signed_in_is_typed_and_sends_nothing(chatgpt):
    assert call("asr.status")["result"]["signed_in"] is False
    response = call("asr.transcribe", audio())
    assert error_data(response) == {"code": "asr_sign_in_required", "retryable": False}
    assert chatgpt.requests == []


def test_an_expired_token_is_refreshed_once_and_the_new_token_is_used(chatgpt):
    sign_in_with(jwt("stale", expires_in=-60))
    assert call("asr.transcribe", audio())["result"] == {"text": "hello world"}
    (refresh,) = chatgpt.of("/oauth/token")
    assert b"grant_type=refresh_token" in refresh.content
    (sent,) = chatgpt.of("/backend-api/transcribe")
    assert NEW_ACCESS_MARK in base64.urlsafe_b64decode(sent.headers["authorization"].split(".")[1] + "==").decode()


def test_a_rejected_token_is_refreshed_once_then_the_clip_is_retried(chatgpt):
    sign_in_with(jwt("revoked"))
    chatgpt.transcribe_replies = [(401, {"error": "nope"}), (200, {"text": "second try"})]
    assert call("asr.transcribe", audio())["result"] == {"text": "second try"}
    assert len(chatgpt.of("/oauth/token")) == 1 and len(chatgpt.of("/backend-api/transcribe")) == 2


def test_a_token_that_stays_rejected_after_one_refresh_needs_a_new_sign_in(chatgpt, caplog):
    caplog.set_level(logging.DEBUG)
    sign_in_with(jwt("revoked"))
    chatgpt.transcribe_replies = [(401, {}), (401, {})]
    response = call("asr.transcribe", audio())
    assert error_data(response) == {"code": "asr_sign_in_required", "retryable": False}
    assert len(chatgpt.of("/oauth/token")) == 1
    no_canary(response, caplog.text)


def test_a_refresh_the_login_refuses_needs_a_new_sign_in_after_one_attempt(chatgpt, caplog):
    caplog.set_level(logging.DEBUG)
    sign_in_with(jwt("stale", expires_in=-60))
    chatgpt.refresh_reply = (400, {"error": "invalid_grant"})
    response = call("asr.transcribe", audio())
    assert error_data(response) == {"code": "asr_sign_in_required", "retryable": False}
    assert len(chatgpt.of("/oauth/token")) == 1 and chatgpt.of("/backend-api/transcribe") == []
    no_canary(response, caplog.text)


@pytest.mark.parametrize("reply,retryable", [
    ((503, {"error": "overloaded"}), True),
    ((429, {}), True),
    ((400, {"error": "bad audio"}), False),
    ((200, {"nope": 1}), True),
    (httpx.ReadTimeout("timed out"), True),
    (httpx.ConnectError("offline"), True),
])
def test_upstream_failure_is_asr_failed_in_plain_words(chatgpt, caplog, reply, retryable):
    caplog.set_level(logging.DEBUG)
    access = jwt("live")
    sign_in_with(access)
    chatgpt.transcribe_replies = [reply]
    response = call("asr.transcribe", audio())
    assert error_data(response) == {"code": "asr_failed", "retryable": retryable}
    assert response["error"]["message"].endswith(".") and "httpx" not in response["error"]["message"]
    no_canary(response, caplog.text)
    assert access not in caplog.text + json.dumps(response)


def test_oversize_clip_is_refused_before_anything_is_sent(chatgpt):
    sign_in_with(jwt("live"))
    big = audio(size=codex_asr.MAX_AUDIO_BYTES + 2)
    assert error_data(call("asr.transcribe", big)) == {"code": "asr_audio_too_large", "retryable": False}
    huge = {"audio_base64": "A" * ((codex_asr.MAX_AUDIO_BYTES // 3 + 2) * 4), "content_type": "audio/mp4"}
    assert error_data(call("asr.transcribe", huge))["code"] == "asr_audio_too_large"
    assert chatgpt.requests == []


def test_too_long_clip_is_refused_from_the_wav_header_or_the_declared_length(chatgpt, monkeypatch):
    sign_in_with(jwt("live"))
    monkeypatch.setattr(codex_asr, "MAX_AUDIO_SECONDS", 2)
    assert error_data(call("asr.transcribe", wav_clip(3)))["code"] == "asr_audio_too_long"
    assert error_data(call("asr.transcribe", {**audio(), "duration_ms": 2500}))["code"] == "asr_audio_too_long"
    assert chatgpt.requests == []
    assert call("asr.transcribe", wav_clip(1))["result"] == {"text": "hello world"}


@pytest.mark.parametrize("params", [
    {"audio_base64": "###", "content_type": "audio/mp4"},
    {"audio_base64": "", "content_type": "audio/mp4"},
    {"audio_base64": "AAAA", "content_type": "text/plain"},
])
def test_unreadable_audio_is_typed(chatgpt, params):
    sign_in_with(jwt("live"))
    assert error_data(call("asr.transcribe", params))["code"] == "asr_invalid_audio"
    assert chatgpt.requests == []


def test_a_pooled_gateway_key_is_never_sent_to_chatgpt(chatgpt, monkeypatch):
    monkeypatch.setattr(auth_codex, "resolve_codex_runtime_credentials",
                        lambda **kw: {"api_key": "gateway-key-canary", "base_url": "https://gateway.example/v1"})
    assert error_data(call("asr.transcribe", audio()))["code"] == "asr_sign_in_required"
    assert chatgpt.requests == []


def test_sign_in_shows_a_code_then_saves_the_login_and_sign_out_removes_it(chatgpt, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    clock = [1000.0]
    monkeypatch.setattr(codex_asr, "_clock", lambda: clock[0])
    started = call("asr.signin.start")["result"]
    assert started["user_code"] == "ABCD-1234" and started["verification_uri"] == "https://auth.openai.com/codex/device"
    assert call("asr.signin.start")["result"]["session_id"] == started["session_id"]
    chatgpt.device_polls = [403, 200]
    poll = {"session_id": started["session_id"]}
    assert call("asr.signin.poll", poll)["result"]["state"] == "pending"
    clock[0] += 5
    assert call("asr.signin.poll", poll)["result"]["state"] == "pending"
    clock[0] += 5
    signed_in = call("asr.signin.poll", poll)
    assert signed_in["result"]["state"] == "signed_in"
    assert call("asr.status")["result"]["signed_in"] is True
    assert call("asr.transcribe", audio())["result"] == {"text": "hello world"}
    assert call("asr.signin.poll", poll)["result"]["state"] == "failed"
    assert call("asr.signout")["result"] == {"signed_in": False}
    assert error_data(call("asr.transcribe", audio()))["code"] == "asr_sign_in_required"
    no_canary(signed_in, caplog.text)


def test_an_expired_sign_in_code_is_reported(chatgpt, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(codex_asr, "_clock", lambda: clock[0])
    started = call("asr.signin.start")["result"]
    clock[0] += codex_asr.SIGN_IN_LIFETIME_SECONDS + 1
    assert call("asr.signin.poll", {"session_id": started["session_id"]})["result"]["state"] == "expired"
