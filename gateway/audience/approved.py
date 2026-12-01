import copy
from typing import Any

from gateway.audience.model import Audience
from gateway.config import Platform
from gateway.session import SessionSource
from hermes_cli.tools_config import _get_platform_tools
from hermes_constants import get_hermes_home
from tools.bot_mode_probe import is_bot_mode_managed

_NOT_A_CHAT = frozenset(
    {Platform.LOCAL, Platform.EMAIL, Platform.API_SERVER, Platform.WEBHOOK, Platform.MSGRAPH_WEBHOOK})
_UNLISTED_SENDER = "hermes-unlisted-sender"


def _approved_by_name(runner: Any, source: SessionSource) -> bool:
    if source.is_bot or not source.user_id or source.audience is not Audience.OWNER:
        return False
    stranger = copy.copy(source)
    stranger.user_id, stranger.user_id_alt, stranger.user_name = _UNLISTED_SENDER, None, None
    stranger.role_authorized = False

    def only_this_sender() -> bool:
        return (runner._principal_authorized(source, allow_adapter_delegation=True)
                and not runner._principal_authorized(stranger, allow_adapter_delegation=True))

    return runner._under_authorization_profile(source, only_this_sender)


def approved_bot_chat(runner: Any, source: SessionSource) -> bool:
    return (source.platform not in _NOT_A_CHAT and is_bot_mode_managed(get_hermes_home())
            and _approved_by_name(runner, source))


def without_bot_cli_pin(config: dict) -> dict:
    pins = config.get("platform_toolsets") or {}
    return {**config, "platform_toolsets": {name: pin for name, pin in pins.items() if name != "cli"}}


def with_bot_chat_toolsets(runner: Any, source: SessionSource, config: dict, enabled: list[str]) -> list[str]:
    if not approved_bot_chat(runner, source):
        return enabled
    return sorted(set(enabled) | _get_platform_tools(without_bot_cli_pin(config), "cli"))
