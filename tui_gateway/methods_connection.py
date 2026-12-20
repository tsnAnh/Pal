"""Per-connection probes: ``ping``, ``gateway.capabilities``, ``client.capabilities`` and ``client.activity``.
Bodies are rebound onto server.py's globals (method_ctx.bind_module) and reference them bare.
"""

from __future__ import annotations

from .method_ctx import HandlerRegistry, bind_module

_registry = HandlerRegistry()
method = _registry.method


def _caller_transport():
    return current_transport() or _stdio_transport


@method("gateway.capabilities")
def _(rid, params: dict) -> dict:
    """What THIS BUILD enforces (a client withholds unless advertised), sourced from the enforcing
    module, never config: a believed-but-absent capability is worse. ``resumed_handshake`` is read
    from the CONNECTION's own transport — the authority answers ``client.hello``, so a socket
    without one says False rather than advertising a fold that would answer -32601."""
    from hermes_cli.active_sessions import PER_SESSION_EXCLUSIVE_SUBMIT
    return _ok(rid, {"per_session_exclusive_submit": bool(PER_SESSION_EXCLUSIVE_SUBMIT),
                     "resumed_handshake": bool(getattr(_caller_transport(), "has_session_authority", False))})


@method("client.capabilities")
def _(rid, params: dict) -> dict:
    """What the calling client handles. ``server_requests: true`` marks this connection as one that answers
    server→client requests; a WebSocket client that never sends it gets every such request failed fast
    instead of stalling the agent for the deadline (#112548). The application (and its answer) is the
    shared ``connection_capabilities`` seam — ``client.hello`` applies the same declaration on its fold."""
    from tui_gateway.connection_capabilities import ClientCapabilitiesRefused, apply_client_capabilities
    try:
        return _ok(rid, apply_client_capabilities(_caller_transport(), params))
    except ClientCapabilitiesRefused as exc:
        return _err(rid, 4001, str(exc))


@method("client.activity")
def _(rid, params: dict) -> dict:
    """Whether the user is at the calling client, for the sessions it shows (gateway/session_presence.py).
    A transport that keeps no presence accepts it and keeps nothing."""
    from gateway.session_presence import report
    if problem := report(_caller_transport(), params):
        return _err(rid, 4001, problem)
    return _ok(rid, {})


@method("ping")
def _(rid, params: dict) -> dict:
    """Cheapest liveness probe, answered on the WS reader thread (works while every agent is mid-turn)
    so a client can tell a half-open socket after sleep/wake."""
    return _ok(rid, {"pong": True})


def register(server) -> None:
    bind_module(globals(), server, skip=("_",))
