import logging
import threading

from .method_ctx import HandlerRegistry, bind_module

logger = logging.getLogger(__name__)
_registry = HandlerRegistry()
method = _registry.method

_STORAGE_INVALID = 4400
_STORAGE_FORBIDDEN = 4403
_STORAGE_UNKNOWN_BOT = 4404
_STORAGE_FAILED = 5410


class _UnknownBot(LookupError):
    pass


def _storage_owner_only(rid, action, failure):
    from pydantic import ValidationError
    from tui_gateway.ws_legacy_fallback import connection_profile_home
    if connection_profile_home() is not None:
        return _err(rid, _STORAGE_FORBIDDEN, "Only the owner can see or change storage")
    try:
        return _ok(rid, action())
    except ValidationError:
        return _err(rid, _STORAGE_INVALID, "That storage setting isn't valid")
    except _UnknownBot:
        return _err(rid, _STORAGE_UNKNOWN_BOT, "That bot doesn't exist")
    except Exception:
        logger.exception("storage RPC failed")
        return _err(rid, _STORAGE_FAILED, failure)


def _storage_usage() -> dict:
    from hermes_constants import get_default_hermes_root
    from disk_storage.report import build_report
    return build_report(get_default_hermes_root())


def _storage_preview() -> dict:
    from hermes_constants import get_default_hermes_root
    from disk_storage.manager import owner_cleaner
    from disk_storage.report import grouped
    plan = owner_cleaner(get_default_hermes_root()).plan()
    return {"bytes": plan.bytes, "items": grouped(plan.candidates)}


def _storage_run_clean(root) -> None:
    from disk_storage.manager import clean
    try:
        clean(root)
    except Exception:
        logger.exception("storage clean-up failed")


def _storage_start_clean() -> dict:
    from hermes_constants import get_default_hermes_root
    from disk_storage.manager import is_cleaning
    root = get_default_hermes_root()
    if is_cleaning(root):
        return {"started": False}
    threading.Thread(target=_storage_run_clean, args=(root,), name="storage-clean", daemon=True).start()
    return {"started": True}


def _storage_configure(params: dict) -> dict:
    from hermes_constants import get_default_hermes_root
    from disk_storage.paths import bot_homes
    from tui_gateway.contracts.storage import StorageConfigureParams
    wanted = StorageConfigureParams.model_validate(params)
    if wanted.bot is not None and wanted.bot not in bot_homes(get_default_hermes_root()):
        raise _UnknownBot
    from hermes_cli.config_store import ConfigStore
    store = ConfigStore.root()
    if wanted.automatic_clean_up is not None:
        store.set_key("storage.mode", "enforce" if wanted.automatic_clean_up else "protect")
    if wanted.bot is not None and wanted.limit_gb is not None:
        store.set_key(f"storage.bot_limits_gb.{wanted.bot}", wanted.limit_gb)
    return _storage_usage()


@method("storage.usage")
def _(rid, params: dict) -> dict:
    return _storage_owner_only(rid, _storage_usage, "Couldn't read storage")


@method("storage.clean.preview")
def _(rid, params: dict) -> dict:
    return _storage_owner_only(rid, _storage_preview, "Couldn't check what can be cleaned up")


@method("storage.clean")
def _(rid, params: dict) -> dict:
    return _storage_owner_only(rid, _storage_start_clean, "Couldn't start the clean-up")


@method("storage.configure")
def _(rid, params: dict) -> dict:
    return _storage_owner_only(rid, lambda: _storage_configure(params), "Couldn't save the storage settings")


def register(server) -> None:
    bind_module(globals(), server, skip=("_",))
