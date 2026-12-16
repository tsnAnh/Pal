"""``claude_login.status``, ``claude_login.set_token`` and ``claude_login.clear``: the host's Claude subscription
login, pasted from the app as a token made by ``claude setup-token`` and kept for every profile.

Owner-only: a connection bound to a bot's ticket is refused, since the login is the host's and shared. The token
is checked with Claude Code before it is saved, never minted here, and appears in no result or log.
Bodies are rebound onto server.py's globals (method_ctx.bind_module) and reference them bare.
"""

import logging

from .method_ctx import HandlerRegistry, bind_module

logger = logging.getLogger(__name__)
_registry = HandlerRegistry()
method = _registry.method

_CLAUDE_FORBIDDEN = 4403
_CLAUDE_INVALID = 4101
_CLAUDE_REJECTED = 4102
_CLAUDE_MISSING = 4104
_CLAUDE_FAILED = 5103


def _claude_owner_refusal(rid):
    from tui_gateway.ws_legacy_fallback import connection_profile_home
    if connection_profile_home() is not None:
        return _err(rid, _CLAUDE_FORBIDDEN, "Only the owner can manage the Claude sign-in")
    return None


def _status_answer(rid):
    from tui_gateway import claude_login
    try:
        return _ok(rid, claude_login.current_status().model_dump(mode="json"))
    except claude_login.ProbeError as exc:
        logger.warning("claude_login status check failed (%s)", exc)
        return _err(rid, _CLAUDE_FAILED, "Couldn't check the Claude sign-in. Try again.")


@method("claude_login.status")
def _(rid, params: dict) -> dict:
    return _claude_owner_refusal(rid) or _status_answer(rid)


@method("claude_login.set_token")
def _(rid, params: dict) -> dict:
    if refusal := _claude_owner_refusal(rid):
        return refusal
    from agent.runtime_scope import bind_profile_scope
    from tui_gateway import claude_login
    try:
        token = claude_login.normalize_token(params.get("token"))
    except claude_login.TokenFormatError as exc:
        return _err(rid, _CLAUDE_INVALID, str(exc))
    try:
        probe = claude_login.verify_token(token)
    except claude_login.CliMissingError:
        return _err(rid, _CLAUDE_MISSING, "Claude Code isn't installed on this computer.")
    except claude_login.ProbeError as exc:
        logger.warning("claude_login token check failed (%s)", exc)
        return _err(rid, _CLAUDE_FAILED, "Couldn't check the token. Try again.")
    if not probe.logged_in:
        return _err(rid, _CLAUDE_REJECTED, "That token wasn't accepted. Run `claude setup-token` again and paste "
                                           "the new token.")
    try:
        with bind_profile_scope(_launch_home(), hydrate_secrets=False):
            claude_login.store_token(token)
    except (OSError, ValueError, RuntimeError) as exc:
        logger.warning("claude_login could not save the token (%s)", type(exc).__name__)
        return _err(rid, _CLAUDE_FAILED, "Couldn't save the token on this computer. Nothing was changed.")
    return _ok(rid, claude_login.accepted_status(probe).model_dump(mode="json"))


@method("claude_login.clear")
def _(rid, params: dict) -> dict:
    if refusal := _claude_owner_refusal(rid):
        return refusal
    from agent.runtime_scope import bind_profile_scope
    from tui_gateway import claude_login
    try:
        with bind_profile_scope(_launch_home(), hydrate_secrets=False):
            claude_login.clear_token()
    except (OSError, ValueError, RuntimeError) as exc:
        logger.warning("claude_login could not remove the token (%s)", type(exc).__name__)
        return _err(rid, _CLAUDE_FAILED, "Couldn't remove the sign-in. Nothing was changed.")
    return _status_answer(rid)


def register(server) -> None:
    bind_module(globals(), server, skip=("_",))
    server._LONG_HANDLERS = server._LONG_HANDLERS | _registry.names()
