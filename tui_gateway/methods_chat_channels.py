"""``chat.channels.*``: per-channel bot settings for Slack and Discord (where the bot answers, how, with which
instructions). Owner connections only, profile-scoped like ``chat.audience.*``; the store and its wire bodies are
``gateway/channel_settings``. Bodies are rebound onto server.py's globals (method_ctx.bind_module).
"""

import logging

from .method_ctx import HandlerRegistry, bind_module

logger = logging.getLogger(__name__)
_registry = HandlerRegistry()
method = _registry.method
_profile_scoped = _registry.profile_scoped


def _channels_run(rid, params: dict, model, call):
    from pydantic import ValidationError
    if refusal := _chat_owner_refusal(rid):
        return refusal
    from gateway.channel_settings.service import scope_from_wire
    from gateway.channel_settings.store import InvalidChange, StaleRevision, StoreCorrupt, scope_to_dict
    from hermes_cli.profiles import get_profile_dir
    try:
        parsed = model.model_validate(params)
        scope = scope_from_wire(parsed.platform.value, parsed.space_id, parsed.channel_id)
        if scope_to_dict(scope)["level"] != parsed.level.value:
            raise ValueError("scope does not fit its level")
        return _ok(rid, call(get_profile_dir(_bot_settings_profile_name(params)), scope, parsed))
    except (ValidationError, ValueError, InvalidChange):
        return _chat_error(rid, "invalid_input")
    except StaleRevision:
        return _chat_error(rid, "stale_revision")
    except StoreCorrupt:
        return _chat_error(rid, "unavailable")


@method("chat.channels.spaces")
@_profile_scoped
def _(rid, params: dict) -> dict:
    if refusal := _chat_owner_refusal(rid):
        return refusal
    from gateway.channel_settings.service import spaces_body
    from gateway.chat_install_runtime import build_service
    from hermes_cli.profiles import get_profile_dir
    bot = _bot_settings_profile_name(params)
    try:
        return _ok(rid, spaces_body(get_profile_dir(bot), build_service(_hermes_home).live_spaces(bot)))
    except Exception as exc:  # health: allow BLE001 -- provider text must not reach the wire or the log, so only the exception type is logged
        logger.warning("chat channel list failed (%s)", type(exc).__name__)
        return _chat_error(rid, "unavailable")


@method("chat.channels.get")
@_profile_scoped
def _(rid, params: dict) -> dict:
    from gateway.channel_settings.service import read
    from tui_gateway.contracts.chat_channels import ChannelScopeParams
    return _channels_run(rid, params, ChannelScopeParams, lambda home, scope, parsed: read(home, scope))


@method("chat.channels.set")
@_profile_scoped
def _(rid, params: dict) -> dict:
    from gateway.channel_settings.service import write
    from tui_gateway.contracts.chat_channels import ChannelsSetParams
    return _channels_run(rid, params, ChannelsSetParams, lambda home, scope, parsed: write(
        home, scope, parsed.changes, parsed.expected_revision))


@method("chat.channels.delete")
@_profile_scoped
def _(rid, params: dict) -> dict:
    from gateway.channel_settings.service import remove
    from tui_gateway.contracts.chat_channels import ChannelsDeleteParams
    return _channels_run(rid, params, ChannelsDeleteParams, lambda home, scope, parsed: remove(
        home, scope, parsed.expected_revision))


def register(server) -> None:
    bind_module(globals(), server, skip=("_",))
