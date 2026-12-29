from .method_ctx import HandlerRegistry, bind_module

_registry = HandlerRegistry()
method = _registry.method
_profile_scoped = _registry.profile_scoped


@method("cron.offers.list")
@_profile_scoped
def _(rid, params: dict) -> dict:
    from tui_gateway import cron_offers
    return _ok(rid, cron_offers.list_offers(str(params.get("session_id") or "")))


@method("cron.offers.accept")
@_profile_scoped
def _(rid, params: dict) -> dict:
    from tui_gateway import cron_offers
    return _ok(rid, cron_offers.answer_offer(str(params.get("id") or ""), accept=True))


@method("cron.offers.dismiss")
@_profile_scoped
def _(rid, params: dict) -> dict:
    from tui_gateway import cron_offers
    return _ok(rid, cron_offers.answer_offer(str(params.get("id") or ""), accept=False))


def register(server) -> None:
    bind_module(globals(), server, skip=("_",))
