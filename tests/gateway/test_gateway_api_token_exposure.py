"""The always-on gateway HTTP listener must not hand its bearer token to any loopback peer.

Local clients authenticate with single-use tickets minted on the owner-only control socket
(SO_PEERCRED). The gateway listener runs gate-off on loopback: a token in ``GET /`` would let
any other OS user on the host use every ``/api/*`` route (``/api/env/reveal``) and
``/api/ws?token=`` without ever touching the socket.
"""
import types

import httpx
import pytest


@pytest.mark.asyncio
async def test_gateway_listener_never_publishes_the_session_token(monkeypatch):
    from gateway.run_api import start_gateway_api, stop_gateway_api
    from hermes_cli import web_server

    monkeypatch.delenv("HERMES_SERVE_HEADLESS", raising=False)
    runner = types.SimpleNamespace(session_runtime_descriptor=None, session_authority=None)

    handle = await start_gateway_api(runner)
    try:
        async with httpx.AsyncClient(base_url=handle.api_origin, trust_env=False) as client:
            assert (await client.get("/api/status")).status_code != 500
            for path in ("/", "/index.html", "/sessions"):
                page = await client.get(path, headers={"accept": "text/html"})
                assert web_server._SESSION_TOKEN not in page.text, path
    finally:
        await stop_gateway_api(handle)
