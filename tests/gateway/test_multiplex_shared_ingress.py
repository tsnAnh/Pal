"""Inbound-port platforms of a SECONDARY profile are served on the default profile's shared listener
at ``/p/<profile>/<path>`` (gateway/platforms/shared_ingress.py).

Invariants: the forwarded request is verified by the NAMED profile's adapter with that profile's
secret and runs under that profile's runtime scope; the un-prefixed path is untouched; a profile
without an adapter for the path is a 404 rather than the default's adapter; a shared-listener
adapter binds no port of its own.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("aiohttp")
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway.config import GatewayConfig, Platform, PlatformConfig
from gateway.platforms.base import BasePlatformAdapter, SendResult
from tests.gateway import port_binder_plugin


def _sig(body: bytes, secret: str) -> str:
    return base64.b64encode(hmac.new(secret.encode(), body, hashlib.sha256).digest()).decode()


@pytest.fixture(autouse=True)
def _port_binder():
    with port_binder_plugin.registered():
        yield


class _Runner:
    """Just enough GatewayRunner for shared_ingress: the served-profile adapter map."""

    def __init__(self, adapters: dict[str, dict[Platform, Any]]):
        self.config = GatewayConfig(multiplex_profiles=True)
        self._profile_adapters = adapters
        self.adapters: dict = {}


class _SignedAdapter(BasePlatformAdapter):
    """A port-binding adapter that verifies an HMAC signature with its own profile's secret."""

    webhook_path = "/signed/webhook"

    def __init__(self, secret: str, profile: str):
        super().__init__(PlatformConfig(enabled=True), Platform(port_binder_plugin.NAME))
        self._secret = secret
        self._shared_listener_profile = profile
        self.set_owner_profile(profile)
        self.seen: list[Path] = []

    async def connect(self, *, is_reconnect=False):
        return True

    async def disconnect(self):
        return None

    async def get_chat_info(self, chat_id):
        return {"id": chat_id}

    async def send(self, chat_id, content, reply_to=None, metadata=None):
        return SendResult(success=True, message_id="m")

    async def _handle_webhook(self, request):
        from hermes_constants import get_hermes_home
        body = await request.read()
        if not hmac.compare_digest(request.headers.get("X-Signature", ""), _sig(body, self._secret)):
            return web.Response(status=401)
        self.seen.append(Path(get_hermes_home()))
        return web.Response(status=200)


async def _publish(adapter, runner) -> None:
    """Wire the adapter's webhook app the way ``connect()`` does, without a bind."""
    from gateway.platforms.shared_ingress import bind_listener
    adapter.gateway_runner = runner
    app = web.Application(client_max_size=1024)
    app.router.add_post(adapter.webhook_path, adapter._handle_webhook)
    bound = await bind_listener(adapter, app, "127.0.0.1", 1, adapter.webhook_path)
    assert bound is None  # shared-listener mode never binds


@pytest.fixture
def mux_home(tmp_path, monkeypatch):
    root = tmp_path / "hermes"
    for name in ("coder", "ops"):
        (root / "profiles" / name).mkdir(parents=True)
        (root / "profiles" / name / ".env").write_text(f"SIGNED_SECRET=secret-{name}\n")
    monkeypatch.setenv("HERMES_HOME", str(root))
    import hermes_constants
    monkeypatch.setattr(hermes_constants, "_default_hermes_root_memo", None)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    from agent import secret_scope
    monkeypatch.setattr(secret_scope, "_MULTIPLEX_ACTIVE", True)
    monkeypatch.setattr(
        "hermes_cli.profiles.profiles_to_serve",
        lambda multiplex: [("default", root), ("coder", root / "profiles" / "coder"), ("ops", root / "profiles" / "ops")])
    return root


async def _shared_listener(runner) -> TestClient:
    """The default profile's listener as the webhook adapter builds it: bare routes + /p/ forwarding."""
    from gateway.platforms.webhook import WebhookAdapter
    listener = WebhookAdapter(PlatformConfig(enabled=True, extra={"port": 1, "routes": {}}))
    listener.gateway_runner = runner
    app = web.Application()
    app.router.add_post("/webhooks/{route_name}", listener._handle_webhook)
    app.router.add_post("/p/{profile}/webhooks/{route_name}", listener._handle_webhook)
    app.router.add_route("*", "/p/{profile}/{tail:.*}", listener._handle_profile_ingress)
    return TestClient(TestServer(app))


@pytest.mark.asyncio
async def test_prefixed_webhook_is_verified_by_the_named_profiles_secret_under_its_scope(mux_home):
    coder, ops = _SignedAdapter("secret-coder", "coder"), _SignedAdapter("secret-ops", "ops")
    platform = Platform(port_binder_plugin.NAME)
    runner = _Runner({"coder": {platform: coder}, "ops": {platform: ops}})
    await _publish(coder, runner)
    await _publish(ops, runner)
    body = b'{"events":[{"type":"probe"}]}'
    async with await _shared_listener(runner) as client:
        ok = await client.post("/p/coder/signed/webhook", data=body,
                               headers={"X-Signature": _sig(body, "secret-coder")})
        assert ok.status == 200
        # ops' secret is rejected at coder's URL — the adapter is per profile, so is the secret.
        wrong = await client.post("/p/coder/signed/webhook", data=body,
                                  headers={"X-Signature": _sig(body, "secret-ops")})
        assert wrong.status == 401
        # The un-prefixed path keeps serving only the default profile's own routes.
        bare = await client.post("/signed/webhook", data=body, headers={"X-Signature": _sig(body, "secret-coder")})
        assert bare.status == 404
        # An unserved profile, and a served profile without that platform, are 404 — never another adapter.
        assert (await client.post("/p/nope/signed/webhook", data=body)).status == 404
        runner._profile_adapters["ops"] = {}
        assert (await client.post("/p/ops/signed/webhook", data=body,
                                  headers={"X-Signature": _sig(body, "secret-ops")})).status == 404
    assert coder.seen == [mux_home / "profiles" / "coder"] and ops.seen == []


@pytest.mark.asyncio
async def test_shared_listener_adapter_records_its_public_ingress_url(mux_home, monkeypatch):
    """Runtime status carries the /p/<profile>/ URL so `gateway status` / the dashboard can show it."""
    writes: list[dict] = []
    monkeypatch.setattr("gateway.status.publish_runtime_status", lambda **kw: writes.append(kw))
    coder = _SignedAdapter("secret-coder", "coder")
    coder._runtime_status_platform_key = "coder:porthook"
    runner = _Runner({"coder": {Platform(port_binder_plugin.NAME): coder}})
    runner.adapters = {Platform.API_SERVER: type("L", (), {"_host": "0.0.0.0", "_port": 8642})()}
    await _publish(coder, runner)
    assert coder._shared_ingress_url == "http://127.0.0.1:8642/p/coder/signed/webhook"
    assert {"platform": "coder:porthook", "ingress_url": coder._shared_ingress_url} == {
        k: v for k, v in writes[-1].items() if k in ("platform", "ingress_url")}
