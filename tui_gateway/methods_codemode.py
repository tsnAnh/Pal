"""Codemode switch JSON-RPC handlers. One owner-level opt-in (``codemode.enabled`` in the default
profile's config.yaml) covers every bot and connector, so both methods read and write that file whatever
profile the caller is focused on. ``available`` is false while the owner has no connected connector, and
the switch cannot be turned on then. Enforcement lives in ``tools/codemode_gate.py``.
Bodies are rebound onto server.py's globals (method_ctx.bind_module) and reference them bare.
"""

from .method_ctx import HandlerRegistry, bind_module

_registry = HandlerRegistry()
method = _registry.method

_CODEMODE_UNAVAILABLE = 4090


def _codemode_state() -> dict:
    from tools.codemode_gate import codemode_available, codemode_enabled

    home = _launch_home()
    return {"enabled": codemode_enabled(home), "available": codemode_available(home)}


@method("codemode.status")
def _(rid, params: dict) -> dict:
    """``{enabled, available}`` for the owner profile, whichever profile asks."""
    return _ok(rid, _codemode_state())


@method("codemode.set")
def _(rid, params: dict) -> dict:
    """Write the owner's switch (idempotent) and answer ``{enabled, available}``. Turning it on while no
    connector is connected is refused with 4090; turning it off always lands."""
    from hermes_cli.config_backend import ConfigWriteError
    from tools.codemode_gate import CODEMODE_CONFIG_KEY, owner_home
    from .launch_profile_policy import profile_config_scope

    wanted = params.get("enabled") is True
    try:
        state = _codemode_state()
        if wanted and not state["available"]:
            return _err(rid, _CODEMODE_UNAVAILABLE, "Connect an app before turning on Codemode.",
                        data={"reason": "codemode_unavailable"})
        if state["enabled"] != wanted:
            with profile_config_scope(owner_home(_launch_home()), launch_home=_launch_home()):
                _write_config_keys({CODEMODE_CONFIG_KEY: wanted})
            state = _codemode_state()
        return _ok(rid, state)
    except ConfigWriteError as e:
        return _err(rid, 4002, str(e))
    except OSError as e:
        return _err(rid, 5098, str(e))


def register(server) -> None:
    bind_module(globals(), server, skip=("_",))
