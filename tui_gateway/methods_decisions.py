import logging

from .method_ctx import HandlerRegistry, bind_module

logger = logging.getLogger(__name__)
_registry = HandlerRegistry()
method = _registry.method
_profile_scoped = _registry.profile_scoped

_DECISIONS_FAILED = 5005


def _decisions_reply(rid, call):
    try:
        from tools.owner_decisions import DecisionStore
        return _ok(rid, call(DecisionStore()))
    except (OSError, ValueError, RuntimeError) as e:
        logger.warning("owner decisions call failed (%s)", type(e).__name__)
        return _err(rid, _DECISIONS_FAILED, "the saved decisions could not be read")


@method("decisions.list")
@_profile_scoped
def _(rid, params: dict) -> dict:
    return _decisions_reply(rid, lambda store: {
        "decisions": [d.public() for d in store.list(include_superseded=True)]})


@method("decisions.revoke")
@_profile_scoped
def _(rid, params: dict) -> dict:
    decision_id = str(params.get("id") or "")
    return _decisions_reply(rid, lambda store: {"ok": store.revoke(decision_id)})


def register(server) -> None:
    bind_module(globals(), server, skip=("_",))
