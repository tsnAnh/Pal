"""Chat WebSocket routes: /api/console and the /api/ws gateway sidecar.

Helpers/state that tests monkeypatch on ``web_server`` stay there and are
reached through the late-binding seam (cycle-safe).
"""

import asyncio
import contextlib
import json
import logging
from typing import Any, Optional

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect

from agent.interrupt_scope import InterruptScope, bind_interrupt_scope
from hermes_cli.backend_retirement import retirement
from hermes_cli.web_deps import LateState, late
from hermes_cli.web_server_chat import (
    _get_console_executor, _ws_auth_ok,
    _ws_close_reason, _ws_gate, _ws_request_is_allowed,
)
from hermes_cli.web_session_sockets import GATEWAY_SOCKET

_log = logging.getLogger("hermes_cli.web_server")
router = APIRouter()

# Late-bound so a test's monkeypatch on the owning module wins at call time.
_profile_scope = late("_profile_scope", "hermes_cli.web_server_profiles")
_resolve_profile_dir = late("_resolve_profile_dir", "hermes_cli.web_server_profiles")
_DASHBOARD_EMBEDDED_CHAT_ENABLED = LateState("_DASHBOARD_EMBEDDED_CHAT_ENABLED")


async def _close_unless_sidecar_allowed(ws: WebSocket, *, allow_internal: bool = False,
                                        socket: Optional[str] = None) -> bool:
    """Pre-accept gates for the /api/ws sidecar:
    4403 when chat is disabled or the request isn't allowed, 4401 on bad auth."""
    if not _DASHBOARD_EMBEDDED_CHAT_ENABLED:
        await ws.close(code=4403)
        return False
    if not _ws_auth_ok(ws, allow_internal=allow_internal, socket=socket):
        await ws.close(code=4401)
        return False
    if not _ws_request_is_allowed(ws):
        await ws.close(code=4403)
        return False
    return True


# --- /api/console: the curated console engine, in-process, exchanging JSON
# frames with the dashboard xterm overlay. Never spawns a PTY, shell or CLI.

_CONSOLE_PROMPT = "hermes> "
_CONSOLE_COMMAND_TIMEOUT_SECONDS = 60.0
# Cancel/timeout interrupt the worker cooperatively; this bounds how long the prompt waits for it to exit.
_CONSOLE_UNWIND_TIMEOUT_SECONDS = 10.0
_CONSOLE_OUTPUT_LIMIT = 50000


def _execute_console_line(
    engine: Any, line: str, *, confirmed: bool, profile: Optional[str], scope: Optional[InterruptScope] = None,
) -> Any:
    # _profile_scope holds a process-wide lock; keep it inside the worker
    # thread and never hold it across awaits.
    with _profile_scope(profile), bind_interrupt_scope(scope):
        return engine.execute(line, confirmed=confirmed)


async def _unwind_console_worker(worker: Any, scope: InterruptScope, reason: str) -> None:
    """Stop the command's worker after cancel/timeout: asyncio can only drop the waiter, so interrupt
    any agent the command forked (closing its provider request) and wait for the thread to exit.
    A user cancel is attributed to the user; only the timeout is a host-issued stop (#112647)."""
    if reason == "cancelled":
        scope.cancel(f"Console command {reason}", tool_reason=None)
    else:
        scope.cancel(f"Console command {reason}")
    if worker.cancel():  # still queued: never ran
        return
    exited = asyncio.wrap_future(worker)
    done, _ = await asyncio.wait({exited}, timeout=_CONSOLE_UNWIND_TIMEOUT_SECONDS)
    if not done:
        exited.cancel()
        _log.warning("console worker still running %ss after %s", _CONSOLE_UNWIND_TIMEOUT_SECONDS, reason)


async def _wait_for_console_worker(worker: Any) -> Any:
    return await asyncio.wait_for(
        asyncio.wrap_future(worker), timeout=_CONSOLE_COMMAND_TIMEOUT_SECONDS,
    )


class _ConsoleSender:
    """Serialises frames onto one console socket and owns the prompt suffix."""

    def __init__(self, ws: WebSocket) -> None:
        self.ws = ws
        self.lock = asyncio.Lock()

    async def send(self, payload: dict[str, Any]) -> None:
        async with self.lock:
            await self.ws.send_json(payload)

    async def prompt(self, **payload: Any) -> None:
        await self.send({**payload, "prompt": _CONSOLE_PROMPT})

    async def error(self, message: str, *, id: Optional[int] = None, command: Optional[str] = None,
                    prompt: Optional[str] = None) -> None:
        # Key order matches the historical frames: type, id, message, command, prompt.
        frame: dict[str, Any] = {"type": "error"}
        if id is not None:
            frame["id"] = id
        frame["message"] = message
        if command is not None:
            frame["command"] = command
        if prompt is not None:
            frame["prompt"] = prompt
        await self.send(frame)

    async def complete(self, status: str, command: str, command_id: int, *, prompt: str = _CONSOLE_PROMPT) -> None:
        await self.send({"type": "complete", "id": command_id, "status": status, "command": command, "prompt": prompt})

    async def error_then_complete(self, message: str, command: str, command_id: int, status: str) -> None:
        await self.error(message, id=command_id, command=command)
        await self.complete(status, command, command_id)

    async def send_result(self, result: Any, *, command_id: int) -> None:
        command = result.command or ""
        status = result.status
        if status == "ok":
            if result.output:
                await self.send({
                    "type": "output", "id": command_id, "stream": "stdout",
                    "data": result.output, "command": command,
                })
            await self.complete("ok", command, command_id)
        elif status == "error":
            await self.error_then_complete(result.output or "Command failed.", command, command_id, "error")
        elif status == "confirm_required":
            await self.prompt(
                type="confirm_required", id=command_id, command=command,
                message=result.confirmation_message or f"Run `{command}`?",
            )
            await self.complete("confirm_required", command, command_id)
        elif status == "clear":
            await self.send({"type": "clear", "id": command_id})
            await self.complete("clear", command, command_id)
        elif status == "exit":
            await self.complete("exit", command, command_id, prompt="")
        else:
            await self.error(f"Unknown console result status: {status}", id=command_id, command=command)


def _console_json_payload(msg: Any) -> tuple[Optional[dict[str, Any]], Optional[str]]:
    raw: str | bytes | None = msg.get("text")
    if raw is None:
        raw = msg.get("bytes")
    if raw is None:
        return None, None
    if isinstance(raw, bytes):
        try:
            raw = raw.decode("utf-8")
        except UnicodeDecodeError:
            return None, "Console frames must be UTF-8 JSON."
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return None, "Console frames must be JSON objects."
    if not isinstance(payload, dict):
        return None, "Console frames must be JSON objects."
    return payload, None


@router.websocket("/api/console")
async def console_ws(ws: WebSocket) -> None:
    gate = await _ws_gate(ws, "console")
    if gate is None:
        return
    peer, mode, cred = gate
    await ws.accept()

    profile = (ws.query_params.get("profile") or "").strip() or None
    out = _ConsoleSender(ws)

    try:
        from hermes_cli.console_engine import HermesConsoleEngine

        engine = HermesConsoleEngine(output_limit=_CONSOLE_OUTPUT_LIMIT)
        if profile and profile.lower() != "current":
            _resolve_profile_dir(profile)
    except HTTPException as exc:
        await out.error(str(exc.detail), prompt="")
        await ws.close(code=4400, reason=_ws_close_reason(str(exc.detail)))
        return
    except Exception as exc:
        _log.exception("console failed to initialize")
        await out.error(f"Console unavailable: {exc}", prompt="")
        await ws.close(code=1011)
        return

    _log.info("console accepted peer=%s mode=%s cred=%s profile=%s", peer, mode, cred, profile or "current")
    await out.prompt(type="ready", profile=profile or "current")

    active_task: asyncio.Task | None = None
    pending_confirmation: Optional[str] = None
    command_generation = 0

    async def run_command(line: str, *, confirmed: bool, command_id: int) -> None:
        nonlocal active_task
        # A command is work a retiring backend must wait for (or refuse), like an agent turn.
        if retirement.acquire():
            return await run_admitted_command(line, confirmed=confirmed, command_id=command_id)
        if command_id == command_generation:
            active_task = None
        await out.error_then_complete("Hermes is restarting; run the command again in a moment.", line, command_id,
                                      "error")

    async def run_admitted_command(line: str, *, confirmed: bool, command_id: int) -> None:
        nonlocal active_task, pending_confirmation, command_generation
        scope = InterruptScope()
        try:
            worker = _get_console_executor().submit(
                _execute_console_line, engine, line, confirmed=confirmed, profile=profile, scope=scope,
            )
        except BaseException:
            retirement.release()
            raise
        # The worker thread, not this waiter, owns the admission: a timed-out or cancelled command
        # whose thread is still running keeps a retiring backend waiting until the thread ends.
        worker.add_done_callback(lambda _worker: retirement.release())
        try:
            result = await _wait_for_console_worker(worker)
        except asyncio.CancelledError:
            await _unwind_console_worker(worker, scope, "cancelled")
            raise
        except TimeoutError:
            await _unwind_console_worker(worker, scope, "timed out")
            if command_id == command_generation:
                pending_confirmation = None
                await out.error_then_complete(
                    "Command timed out. Hermes Console returned to the prompt.", line, command_id, "timeout",
                )
        except Exception as exc:  # health: allow BLE001 -- any command failure ends at its prompt; traceback logged
            if command_id == command_generation:
                pending_confirmation = None
                _log.exception("console command failed")
                await out.error_then_complete(str(exc) or exc.__class__.__name__, line, command_id, "error")
        else:
            if command_id != command_generation:
                return
            pending_confirmation = result.command if result.status == "confirm_required" else None
            await out.send_result(result, command_id=command_id)
            if result.status == "exit":
                await ws.close(code=1000)
        finally:
            if command_id == command_generation:
                active_task = None

    def start_command(line: str, *, confirmed: bool = False) -> None:
        nonlocal active_task, command_generation
        command_generation += 1
        active_task = asyncio.create_task(run_command(line, confirmed=confirmed, command_id=command_generation))

    try:
        while True:
            try:
                msg = await ws.receive()
            except RuntimeError:
                break
            if msg.get("type") == "websocket.disconnect":
                break

            payload, error = _console_json_payload(msg)
            if error:
                await out.prompt(type="error", message=error)
                continue
            if payload is None:
                continue

            frame_type = str(payload.get("type") or "").strip().lower()
            if frame_type == "ping":
                await out.prompt(type="pong")
                continue

            if frame_type == "cancel":
                if active_task and not active_task.done():
                    command_generation += 1
                    task, active_task = active_task, None
                    task.cancel()
                    # Report cancelled only once the worker (and any provider request it owns) is gone.
                    with contextlib.suppress(asyncio.CancelledError):
                        await task
                    pending_confirmation = None
                    await out.prompt(type="complete", status="cancelled")
                elif pending_confirmation:
                    pending_confirmation = None
                    await out.prompt(type="complete", status="cancelled")
                else:
                    await out.prompt(type="complete", status="idle")
                continue

            if active_task and not active_task.done():
                await out.prompt(type="error", message="A console command is already running.")
                continue

            if frame_type == "confirm":
                command = str(payload.get("command") or pending_confirmation or "").strip()
                if not pending_confirmation:
                    await out.prompt(type="error", message="No command is waiting for confirmation.")
                    continue
                if command != pending_confirmation:
                    await out.prompt(type="error", message="Confirmation does not match the pending command.")
                    continue
                pending_confirmation = None
                start_command(command, confirmed=True)
                continue

            if frame_type in {"input", "command"}:
                line = str(payload.get("line") or payload.get("command") or "").strip()
                if not line:
                    await out.prompt(type="complete", status="ok")
                    continue
                if pending_confirmation:
                    await out.prompt(
                        type="error",
                        message="Confirm or cancel the pending command before running another one.",
                    )
                    continue
                start_command(line)
                continue

            await out.prompt(type="error", message=f"Unsupported console frame: {frame_type or '?'}")
    except WebSocketDisconnect:
        pass
    finally:
        if active_task and not active_task.done():
            active_task.cancel()
            try:
                await active_task
            except (asyncio.CancelledError, Exception):
                pass


# --- /api/ws: JSON-RPC sidecar for the Chat tab. Drives the same
# tui_gateway.dispatch surface Ink uses over stdio so the dashboard can render
# structured metadata next to the xterm; both transports bind to the same
# session id, so agent emits fan out to both sinks.


def _authority_for_ticket_home(authority, home: str):
    """The authority serving *home*: *authority* itself for its own home, else the served sibling,
    or None when this process does not serve it."""
    from pathlib import Path

    from gateway.session_authorities import authority_for_home
    if Path(authority.profile_id).resolve() == Path(home).resolve():
        return authority
    return authority_for_home(getattr(authority, 'runner', None), home)


@router.websocket("/api/ws")
async def gateway_ws(ws: WebSocket) -> None:
    if not await _close_unless_sidecar_allowed(ws, allow_internal=True, socket=GATEWAY_SOCKET):
        return
    relay = getattr(ws.app.state, "session_relay", None)
    if relay is not None:
        # Standalone process with dashboard.sessions=gateway: the gateway runs every turn
        # (``web_server_session_relay``), except on a host where no gateway runs and none may be
        # started from here: there this process stays the owner, as on main. Profile-bound Webapp
        # tickets are routed by the relay to the ticket's profile gateway (refusing cross-profile
        # ``?profile=`` mismatches with 4403, and allowing local fallback only for the launch home).
        await relay.relay(ws, getattr(ws, "_hermes_auth_identity", None), getattr(ws, "_hermes_ws_subprotocol", None),
                          local=lambda: _gateway_ws_in_process(ws))
        return
    await _gateway_ws_in_process(ws)


def _socket_handler(owned: bool):
    """``tui_gateway.ws.handle_ws``; with *owned* (a gateway answers this socket) also what its first request imports."""
    if owned:
        from gateway.session_controls import preload_handler_modules
        preload_handler_modules()
    from tui_gateway.ws import handle_ws
    return handle_ws


async def _gateway_ws_in_process(ws: WebSocket) -> None:
    """Main's path: the in-process dispatcher (or this process's composed authority) answers the socket."""
    from hermes_cli.mcp_startup import start_deferred_mcp_discovery_now

    # Off-loop: the first window after a start imports it all, 150-250 ms in which no other chat would move.
    handle_ws = await asyncio.to_thread(_socket_handler, getattr(ws.app.state, "session_authority", None) is not None)
    # First chat client of a standalone dashboard: fire the discovery armed at boot (no-op
    # otherwise). Off-loop: the first act is a config read + the ~350 ms `mcp` SDK import.
    await asyncio.to_thread(start_deferred_mcp_discovery_now)

    # The authenticated identity (ticket / internal credential) stamped by
    # _ws_auth_reason becomes the identity authority for session ownership and
    # relay authorship. None on the legacy token path.
    identity = getattr(ws, "_hermes_auth_identity", None)
    authority = getattr(ws.app.state, "session_authority", None)
    if authority is not None and identity is None:
        # The upgrade gate above has already verified the legacy token. Do not
        # infer owner permissions from an identityless connection downstream.
        identity = {'user_id': 'legacy-token-owner', 'provider': 'session-token',
                    'profile_id': authority.profile_id, 'instance_id': authority.instance_id,
                    'capabilities': ['session:create', 'session:read', 'session:submit',
                                     'session:control', 'session:approve', 'session:respond']}
    if identity is not None:
        # The dashboard gate authorizes the whole host (its REST routes take ``?profile=`` for
        # every profile), so its socket may select any served sibling too.
        identity = {**identity, 'profile_scope': 'host'}
    ticket_home = getattr(ws, "_hermes_ticket_profile_home", None)
    served = authority
    if ticket_home and authority is None:
        # Only the gateway mints a profile-bound ticket, and it unbinds its authority while the
        # listener stops: serving the launch profile now would answer the tab for the wrong one.
        await ws.close(code=1013)
        return
    if ticket_home and identity is not None:
        # A Webapp tab's ticket names its profile (``webapp.issue_gateway_ticket``): bind the socket
        # to that home's authority, as a native ticket does (``gateway/run_api.py``), so a request
        # that names no profile is answered for the tab's profile, not the launch profile.
        served = _authority_for_ticket_home(authority, ticket_home)
        if served is None:
            await ws.close(code=4403)
            return
        ws.scope['hermes.session_authority'] = served
        identity = {**identity, 'profile_id': served.profile_id, 'instance_id': served.instance_id}
    # The socket runs in the served profile's scope, as a native ticket's does (``gateway/run_api.py``):
    # legacy handlers (billing, usage, subscription) read that profile's secrets with no scope of
    # their own, and a multiplexed gateway refuses an unscoped read.
    profile_scope = contextlib.nullcontext()
    if served is not None:
        from gateway.session_authorities import owner_scope
        profile_scope = owner_scope(served)
    with profile_scope:
        await handle_ws(
            ws,
            auth_identity=identity,
            operator=True,  # The dashboard upgrade gate above has verified this operator.
            subprotocol=getattr(ws, "_hermes_ws_subprotocol", None),
        )
