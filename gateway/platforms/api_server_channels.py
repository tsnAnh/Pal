"""Per-channel bot settings over HTTP: ``GET/POST/DELETE /v1/channels`` and ``GET /v1/spaces``.

Behind the owner key (``_check_auth``); the ``/p/<profile>/`` mirrors address another served profile's store.
The bodies are ``gateway/channel_settings/service.py``'s, the same ones the ``chat.channels.*`` RPCs return.
"""
import asyncio
import logging
from typing import Any

from aiohttp import web

from gateway.channel_settings.service import LiveSpace, read, remove, scope_from_wire, spaces_body, write
from gateway.channel_settings.store import InvalidChange, StaleRevision, StoreCorrupt

logger = logging.getLogger(__name__)

_STATUS = {"invalid_input": 400, "stale_revision": 409, "unavailable": 503}
_MESSAGES = {
    "invalid_input": "Check the platform, space, channel and values and try again",
    "stale_revision": "Settings changed elsewhere. Reload and try again",
    "unavailable": "Channels could not be loaded right now. Try again",
}


def _error(code: str) -> web.Response:
    return web.json_response({"error": {"code": code, "message": _MESSAGES[code]}}, status=_STATUS[code])


def _http_routes(self) -> list[tuple[str, str, Any]]:
    def route(handler):
        async def run(request: web.Request) -> web.Response:
            if (denied := self._check_auth(request)) is not None:
                return denied
            return await handler(self, request)
        return run
    return [
        ("GET", "/v1/channels", route(_get)),
        ("POST", "/v1/channels", route(_post)),
        ("DELETE", "/v1/channels", route(_delete)),
        ("GET", "/v1/spaces", route(_spaces)),
    ]


def _bot() -> str:
    from gateway.platforms.api_server import _api_request_profile
    from gateway.platforms.api_server_room_grants import request_target_profile
    return request_target_profile(_api_request_profile)


def _home():
    from hermes_cli.profiles import get_profile_dir
    return get_profile_dir(_bot())


def _scope(source: Any):
    return scope_from_wire(source.get("platform"), source.get("space") or None, source.get("channel") or None)


def _view(body: dict, request: web.Request) -> web.Response:
    if request.query.get("effective") != "1":
        body = {key: value for key, value in body.items() if key != "effective"}
    return web.json_response(body)


async def _guarded(call, request: web.Request) -> web.Response:
    try:
        return _view(await asyncio.to_thread(call), request)
    except (ValueError, InvalidChange):
        return _error("invalid_input")
    except StaleRevision:
        return _error("stale_revision")
    except StoreCorrupt:
        return _error("unavailable")


def _expected_revision(raw: Any) -> int | None:
    if raw is None or raw == "":
        return None
    if isinstance(raw, bool) or not isinstance(raw, (int, str)):
        raise ValueError("expected_revision must be a number")
    return int(raw)


async def _get(self, request: web.Request) -> web.Response:
    def call():
        return read(_home(), _scope(request.query))
    return await _guarded(call, request)


async def _post(self, request: web.Request) -> web.Response:
    try:
        body = await request.json()
    except ValueError:
        return _error("invalid_input")
    if not isinstance(body, dict):
        return _error("invalid_input")

    def call():
        source = {key: body.get(key, request.query.get(key)) for key in ("platform", "space", "channel")}
        changes = body.get("changes")
        if not isinstance(changes, dict):
            raise ValueError("changes must be an object")
        return write(_home(), _scope(source), changes, _expected_revision(body.get("expected_revision")))
    return await _guarded(call, request)


async def _delete(self, request: web.Request) -> web.Response:
    def call():
        return remove(_home(), _scope(request.query), _expected_revision(request.query.get("expected_revision")))
    return await _guarded(call, request)


def _live_spaces(bot: str) -> list[LiveSpace]:
    from gateway.chat_install_runtime import build_service
    from hermes_constants import get_process_hermes_home
    return build_service(get_process_hermes_home()).live_spaces(bot)


async def _spaces(self, request: web.Request) -> web.Response:
    bot = _bot()
    try:
        live = await asyncio.to_thread(_live_spaces, bot)
        return web.json_response(await asyncio.to_thread(spaces_body, _home(), live))
    except Exception as exc:  # health: allow BLE001 -- provider text must not reach the wire or the log, so only the exception type is logged
        logger.warning("channel list failed (%s)", type(exc).__name__)
        return _error("unavailable")
