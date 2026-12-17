"""Inbound-port platforms of a SECONDARY profile are served on the default profile's shared listener
at ``/p/<profile>/<path>`` (gateway/platforms/shared_ingress.py).

Invariants: the forwarded request is verified by the NAMED profile's adapter with that profile's
secret and runs under that profile's runtime scope; the un-prefixed path is untouched; a profile
without an adapter for the path is a 404 rather than the default's adapter; a shared-listener
adapter binds no port of its own.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("aiohttp")
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway.config import GatewayConfig, Platform, PlatformConfig


class _Runner:
    """Just enough GatewayRunner for shared_ingress: the served-profile adapter map."""

    def __init__(self, adapters: dict[str, dict[Platform, Any]]):
        self.config = GatewayConfig(multiplex_profiles=True)
        self._profile_adapters = adapters
        self.adapters: dict = {}


def _graph_adapter(client_state: str, profile: str):
    from gateway.platforms.msgraph_webhook import MSGraphWebhookAdapter
    adapter = MSGraphWebhookAdapter(PlatformConfig(enabled=True, extra={
        "client_state": client_state, "host": "127.0.0.1", "port": 1}))
    adapter._shared_listener_profile = profile
    adapter.set_owner_profile(profile)
    return adapter


async def _publish_graph(adapter, runner) -> list[tuple[str, Path]]:
    """Wire the Graph webhook app the way ``connect()`` does, without a bind, and record the
    HERMES_HOME each accepted notification was scheduled under."""
    from gateway.platforms.shared_ingress import bind_listener
    from hermes_constants import get_hermes_home
    seen: list[tuple[str, Path]] = []
    adapter.gateway_runner = runner

    async def schedule(notification, event):
        seen.append((notification.get("changeType"), Path(get_hermes_home())))

    adapter._schedule_notification = schedule
    app = web.Application(client_max_size=1024)
    app.router.add_post(adapter._webhook_path, adapter._handle_notification)
    bound = await bind_listener(adapter, app, "127.0.0.1", 1, adapter._webhook_path)
    assert bound is None
    return seen


def _graph_body(client_state: str) -> bytes:
    return json.dumps({"value": [{"changeType": "created", "clientState": client_state,
                                  "resource": "users/u/messages/m"}]}).encode()


@pytest.fixture
def mux_home(tmp_path, monkeypatch):
    root = tmp_path / "hermes"
    for name in ("coder", "ops"):
        (root / "profiles" / name).mkdir(parents=True)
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
async def test_prefixed_graph_webhook_is_verified_by_the_named_profiles_secret_under_its_scope(mux_home):
    coder, ops = _graph_adapter("secret-coder", "coder"), _graph_adapter("secret-ops", "ops")
    graph = Platform.MSGRAPH_WEBHOOK
    runner = _Runner({"coder": {graph: coder}, "ops": {graph: ops}})
    coder_seen, ops_seen = await _publish_graph(coder, runner), await _publish_graph(ops, runner)
    async with await _shared_listener(runner) as client:
        ok = await client.post("/p/coder/msgraph/webhook", data=_graph_body("secret-coder"))
        assert ok.status == 202
        wrong = await client.post("/p/coder/msgraph/webhook", data=_graph_body("secret-ops"))
        assert wrong.status == 403
        bare = await client.post("/msgraph/webhook", data=_graph_body("secret-coder"))
        assert bare.status == 404
        assert (await client.post("/p/nope/msgraph/webhook", data=_graph_body("secret-coder"))).status == 404
        runner._profile_adapters["ops"] = {}
        assert (await client.post("/p/ops/msgraph/webhook", data=_graph_body("secret-ops"))).status == 404
    assert [t for t, _ in coder_seen] == ["created"] and ops_seen == []
    assert coder_seen[0][1] == mux_home / "profiles" / "coder"


@pytest.mark.asyncio
async def test_shared_listener_adapter_records_its_public_ingress_url(mux_home, monkeypatch):
    """Runtime status carries the /p/<profile>/ URL so `gateway status` / the dashboard can show it."""
    writes: list[dict] = []
    monkeypatch.setattr("gateway.status.publish_runtime_status", lambda **kw: writes.append(kw))
    coder = _graph_adapter("secret-coder", "coder")
    coder._runtime_status_platform_key = "coder:msgraph_webhook"
    runner = _Runner({"coder": {Platform.MSGRAPH_WEBHOOK: coder}})
    runner.adapters = {Platform.API_SERVER: type("L", (), {"_host": "0.0.0.0", "_port": 8642})()}
    await _publish_graph(coder, runner)
    assert coder._shared_ingress_url == "http://127.0.0.1:8642/p/coder/msgraph/webhook"
    assert {"platform": "coder:msgraph_webhook", "ingress_url": coder._shared_ingress_url} == {
        k: v for k, v in writes[-1].items() if k in ("platform", "ingress_url")}
