from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from agent.vault_store import VaultError, VaultStore
from gateway.profile_routing import match_profile_route, parse_profile_routes
from hermes_constants import get_default_hermes_root

from .api import DiscordGone, DiscordSetupError
from .default_profile import DEFAULT_BOT, PLATFORM, ProfileRoutes
from .listed_threads import ListedThreads
from .naming import DEFAULT_AVATAR_URL, webhook_name
from .pending import PendingAccess
from .records import DiscordRecords
from .refused import RefusalLog
from .thread_scope import ThreadScopes

logger = logging.getLogger(__name__)

REPAIR_COOLDOWN_S = 60.0
ProvisionWebhook = Callable[[str, str, str], None]


@dataclass(frozen=True)
class WebhookEndpoint:
    bot: str
    channel_id: str
    webhook_id: str
    url: str = field(repr=False)
    username: str | None
    avatar_url: str | None


@dataclass(frozen=True)
class BotChoice:
    name: str
    display_name: str


def _provision_space_webhook(bot: str, guild_id: str, channel_id: str) -> None:
    from .provider import DiscordProvider
    DiscordProvider().ensure_space_webhook(bot, guild_id, channel_id)


def _display_name(bot: str) -> str:
    try:
        from gateway.chat_slack.provider import profile_identity
        return profile_identity(bot).display_name or bot
    except Exception:  # health: allow BLE001 -- a profile that cannot be read still keeps its name in the list
        return bot


class DiscordBots:
    def __init__(self, *, records: DiscordRecords | None = None, vault: VaultStore | None = None,
                 routes: ProfileRoutes | None = None, home: Path | None = None,
                 repair: Callable[[str, Path], None] | None = None,
                 display_name: Callable[[str], str] = _display_name,
                 provision: ProvisionWebhook = _provision_space_webhook,
                 clock: Callable[[], float] = time.monotonic):
        self._records, self._vault, self._routes = records, vault, routes
        self._home, self._repair, self._display_name, self._clock = home, repair, display_name, clock
        self._provision = provision
        self._provision_lock = threading.Lock()
        self._provision_at: dict[tuple[str, str], float] = {}
        self._pending_access: PendingAccess | None = None
        self._listed_threads: ListedThreads | None = None
        self.refusals = RefusalLog()
        self._lock = threading.Lock()
        self._repair_at: dict[str, float] = {}

    @property
    def records(self) -> DiscordRecords:
        if self._records is None:
            self._records = DiscordRecords()
        return self._records

    @property
    def pending_access(self) -> PendingAccess:
        if self._pending_access is None:
            self._pending_access = PendingAccess()
        return self._pending_access

    @property
    def listed_threads(self) -> ListedThreads:
        if self._listed_threads is None:
            self._listed_threads = ListedThreads()
        return self._listed_threads

    @staticmethod
    def thread_scopes(raw: object) -> ThreadScopes:
        return ThreadScopes.parse(raw)

    @property
    def routes(self) -> ProfileRoutes:
        if self._routes is None:
            self._routes = ProfileRoutes()
        return self._routes

    def _vault_store(self) -> VaultStore:
        if self._vault is None:
            self._vault = VaultStore(get_default_hermes_root() / "vault")
        return self._vault

    def _installed(self) -> list[dict[str, Any]]:
        return [record for record in self.records.apps() if record.get("webhook_id") and record.get("channel_id")]

    def bot_channel_ids(self) -> frozenset[str]:
        return frozenset(
            str(channel) for record in self._installed()
            for channel in (record["channel_id"], *record.get("extra_channel_ids", [])))

    def home_channel_ids(self) -> frozenset[str]:
        return frozenset(str(record["channel_id"]) for record in self._installed())

    def has_webhook(self, channel_id: str) -> bool:
        return any(self._webhook_in(record, channel_id) for record in self._installed())

    def answering_bot(self, channel_id: str, parent_id: str | None = None, guild_id: str | None = None) -> str:
        matched = match_profile_route(
            parse_profile_routes(self.routes.entries()), PLATFORM, guild_id=guild_id, chat_id=channel_id,
            thread_id=channel_id if parent_id else None, parent_chat_id=parent_id)
        return matched.profile if matched else DEFAULT_BOT

    def bot_display_name(self, bot: str) -> str:
        name = self._display_name(bot)
        return "Pal" if name == DEFAULT_BOT else name

    def owner_ids(self) -> frozenset[str]:
        return frozenset(str(record["owner_id"]) for record in self._installed() if record.get("owner_id"))

    def webhook_ids(self) -> frozenset[str]:
        return frozenset(
            str(webhook["webhook_id"]) for record in self._installed()
            for webhook in ({"webhook_id": record["webhook_id"]}, *(record.get("space_webhooks") or {}).values()))

    def installed_bots(self) -> list[BotChoice]:
        names = {str(record["bot"]) for record in self._installed() if record.get("bot")}
        return sorted((BotChoice(name, self._display_name(name)) for name in names),
                      key=lambda choice: choice.display_name.lower())

    def default_display_name(self) -> str:
        return self._display_name(DEFAULT_BOT)

    def endpoint_for(self, channel_id: str) -> WebhookEndpoint | None:
        record = next((r for r in self._installed()
                       if channel_id in (str(r["channel_id"]), *map(str, r.get("extra_channel_ids", [])))), None)
        if record is None:
            return None
        bot = str(record.get("bot") or "")
        webhook = self._webhook_in(record, channel_id) or self._provisioned(record, channel_id)
        if webhook is None:
            return None
        webhook_id, item_id = webhook
        try:
            url = str(self._vault_store().resolve_secret(item_id).get("api_key") or "")
        except VaultError:
            url = ""
        if not url:
            logger.warning("discord webhook secret for bot %s is missing; replies use the Pal app until repaired", bot)
            self.flag_repair(bot)
            return None
        return WebhookEndpoint(bot=bot, channel_id=channel_id, webhook_id=webhook_id, url=url,
                               username=webhook_name(str(record.get("webhook_name") or self._display_name(bot))),
                               avatar_url=record.get("webhook_avatar_url") or DEFAULT_AVATAR_URL)

    @staticmethod
    def _webhook_in(record: dict[str, Any], channel_id: str) -> tuple[str, str] | None:
        if str(record["channel_id"]) == channel_id:
            return str(record["webhook_id"]), str(record.get("webhook_item_id") or "")
        known = (record.get("space_webhooks") or {}).get(channel_id)
        return (str(known["webhook_id"]), str(known["webhook_item_id"])) if known else None

    def _provisioned(self, record: dict[str, Any], channel_id: str) -> tuple[str, str] | None:
        bot, guild_id = str(record.get("bot") or ""), str(record.get("guild_id") or "")
        with self._provision_lock:
            fresh = self._webhook_in(self.records.app(bot, guild_id), channel_id)
            if fresh is not None:
                return fresh
            now = self._clock()
            last = self._provision_at.get((bot, channel_id))
            if last is not None and now - last < REPAIR_COOLDOWN_S:
                return None
            self._provision_at[(bot, channel_id)] = now
            try:
                self._provision(bot, guild_id, channel_id)
            except (DiscordGone, DiscordSetupError, VaultError) as exc:
                logger.warning("discord webhook for bot %s in channel %s not created (%s); posting as the Pal app",
                               bot, channel_id, type(exc).__name__)
                return None
            return self._webhook_in(self.records.app(bot, guild_id), channel_id)

    def flag_repair(self, bot: str) -> bool:
        now = self._clock()
        with self._lock:
            last = self._repair_at.get(bot)
            if last is not None and now - last < REPAIR_COOLDOWN_S:
                return False
            self._repair_at[bot] = now
        home = self._home or get_default_hermes_root()
        repair = self._repair
        if repair is None:
            from gateway.chat_identity_sync import schedule_identity_sync as repair
        repair(bot, home)
        return True

    def direct_bot(self, channel_id: str) -> str | None:
        return self.routes.direct_bot(channel_id)

    def select_direct_bot(self, runner: Any, channel_id: str, bot: str | None) -> bool:
        changed = self.routes.clear_direct(channel_id) if bot in (None, DEFAULT_BOT) else self.routes.set_direct(channel_id, bot)
        if changed and runner is not None:
            self.routes.apply_in_process(runner)
        return changed
