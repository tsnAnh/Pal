"""``gateway.trust_env: false`` builds aiohttp sessions that never read the proxy environment, so a
Discord send goes direct and its real API error (status, body) is kept even when an
inherited ``HTTPS_PROXY`` holds a secret. With the default ``trust_env: true`` the same send goes
through that proxy and only ``<ExceptionType> via <host:port>`` is shown.

Each case drives the real standalone sender against a local aiohttp server.
"""

import asyncio
from types import SimpleNamespace
from urllib.parse import unquote

import pytest

web = pytest.importorskip("aiohttp.web")

_SECRET = "http://bob:qzxqzxqzx@127.0.0.1:1"
_DISCORD_BODY = '{"message": "401: Unauthorized", "code": 0}'


async def _serve(status, body, send):
    async def handler(request):
        return web.Response(status=status, text=body, content_type="application/json")

    app = web.Application()
    app.router.add_route("*", "/{tail:.*}", handler)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    try:
        return await asyncio.wait_for(send(f"http://127.0.0.1:{port}"), 60)
    finally:
        await runner.cleanup()


def _discord(monkeypatch):
    from plugins.platforms.discord import adapter as discord

    async def send(base):
        monkeypatch.setattr(discord, "_rest_url", lambda path: f"{base}/api/v10/{path}")
        return await discord._standalone_send(SimpleNamespace(token="tok", extra={}), "123", "hi")

    return _serve(401, _DISCORD_BODY, send), "Discord API error (401): " + _DISCORD_BODY


@pytest.mark.parametrize("trust_env", [False, True])
@pytest.mark.parametrize("sender", [_discord], ids=["discord"])
def test_trust_env_false_keeps_the_real_api_error(tmp_path, monkeypatch, sender, trust_env):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    (tmp_path / "config.yaml").write_text(f"gateway:\n  trust_env: {str(trust_env).lower()}\n")
    for name in ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY", "https_proxy", "http_proxy", "all_proxy",
                 "NO_PROXY", "no_proxy"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HTTPS_PROXY", _SECRET)
    monkeypatch.setenv("HTTP_PROXY", _SECRET)
    run, real_text = sender(monkeypatch)
    error = str(asyncio.run(run).get("error") or "")
    assert "qzx" not in error and "qzx" not in unquote(error), error
    if trust_env:  # proxied through the dead secret proxy: redacted to type + host:port
        assert " via http://127.0.0.1:1" in error and real_text not in error, error
    else:
        assert real_text in error, error

