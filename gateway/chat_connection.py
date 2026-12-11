"""Whether a bot is connected to a chat platform, the one answer the connection list, the send grant and the
audience screens share. An installation in the install store counts; so does a Slack bot linked by its own bot and
app tokens, which has no installation."""

from __future__ import annotations

from dataclasses import dataclass

from gateway.chat_install_store import ChatInstallStore
from tui_gateway.contracts.chat_provider import InstallationStatus

TOKEN_LINKED_PLATFORM = "slack"
TOKEN_LINKED_LIVE_STATES = frozenset({"connected", "starting"})


@dataclass(frozen=True)
class Connection:
    provider_id: str
    connected: bool = False
    needs_reauth: bool = False
    workspace_id: str | None = None
    workspace_name: str | None = None


def token_linked(bot: str, platform: str) -> bool:
    if platform != TOKEN_LINKED_PLATFORM:
        return False
    from gateway.chat_install_runtime import bot_profile_scope
    from hermes_cli.web_routers import messaging
    entry = messaging._require_platform(platform)
    with bot_profile_scope(bot) as scoped_dir:
        payload = messaging._platform_payloads(scoped_dir, [entry])[0]
    return bool(payload["configured"]) and payload["state"] in TOKEN_LINKED_LIVE_STATES


def connection_of(store: ChatInstallStore, bot: str, platform: str) -> Connection:
    rows = [item for item in store.installations(bot) if item.provider_id == platform]
    for status in (InstallationStatus.active, InstallationStatus.needs_reauth):
        for item in rows:
            if item.status is status:
                return Connection(platform, status is InstallationStatus.active, status is InstallationStatus.needs_reauth,
                                  item.workspace_id, item.workspace_name)
    return Connection(platform, token_linked(bot, platform))


def is_connected(home, bot: str, platform: str) -> bool:
    return connection_of(ChatInstallStore(home), bot, platform).connected
