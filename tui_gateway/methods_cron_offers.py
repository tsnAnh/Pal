from .method_ctx import HandlerRegistry, bind_module

_registry = HandlerRegistry()
method = _registry.method
_profile_scoped = _registry.profile_scoped


@method("cron.offers.list")
@_profile_scoped
def _(rid, params: dict) -> dict:
    from tui_gateway import cron_offers
    return _ok(rid, cron_offers.list_offers(
        str(params.get("session_id") or ""), include_settled=params.get("include_settled") is True))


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


@method("cron.offers.set_enabled")
@_profile_scoped
def _(rid, params: dict) -> dict:
    from hermes_cli.config_backend import ConfigWriteError
    from tui_gateway import cron_offers
    if not isinstance(params.get("enabled"), bool):
        return _err(rid, 4002, "enabled must be true or false")
    try:
        if cron_offers.offers_enabled() != params["enabled"]:
            _write_config_key(cron_offers.PROACTIVE_KEY, params["enabled"])
        return _ok(rid, {"enabled": cron_offers.offers_enabled()})
    except ConfigWriteError as e:
        return _err(rid, 4002, str(e))
    except OSError as e:
        return _err(rid, 5098, str(e))


def register(server) -> None:
    bind_module(globals(), server, skip=("_",))
