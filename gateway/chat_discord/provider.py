from __future__ import annotations

import logging
import re
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from agent.vault_store import VaultError, VaultStore
from gateway.chat_slack.icon import store_icon
from gateway.chat_slack.provider import profile_identity
from hermes_constants import get_default_hermes_root
from tui_gateway.chat_install import (
    DISCORD_CAPABILITIES,
    DISCORD_IDENTITY_POLICY,
    BotIdentitySource,
    ChatProvider,
    IdentityUpdate,
    SpaceJoin,
    SpaceTaken,
)
from tui_gateway.contracts.chat_provider import (
    AdapterFailure,
    AdapterState,
    AdapterStatus,
    Capabilities,
    IdentityProjection,
    IdentityUpdateOutcome,
    Installation,
    InstallationStatus,
    NextAction,
    NextActionKind,
    SetupErrorCode,
    SetupState,
    SpaceJoinOutcome,
    SpaceKind,
    SpaceLeaveOutcome,
    SpaceRef,
)

from .api import (
    BOT_NOT_IN_SERVER, MISSING_ACCESS, MISSING_INTENT, MISSING_PERMISSION, MISSING_PERMISSIONS, NO_TOKEN, DiscordApi,
    DiscordGone, DiscordSetupError,
)
from .access import SNOWFLAKE, DiscordAccess
from .default_profile import OwnerAllowlist, ProfileRoutes, RouteConflict
from .naming import CATEGORY_NAME, avatar_data_uri, unique_channel_name, webhook_name
from .pending import PendingAccess
from .records import DiscordRecords
from .rest import GUILD_CATEGORY, GUILD_TEXT, DiscordRest, webhook_avatar_url, webhook_url
from .shared_adapter import SharedAdapter, failed

logger = logging.getLogger(__name__)

PLATFORM_KEY = "discord"
_SPACES_LOCK = threading.Lock()
MENTION = re.compile(r"<@!?(\d{1,20})>")
_NO_ACTION = NextAction(kind=NextActionKind.none, action_id="none")
_NEEDS_ACCESS = NextAction(kind=NextActionKind.button, action_id="grant_channel_access")


HOME_CHANNEL_ENV = "DISCORD_HOME_CHANNEL"


_ADAPTER_ERRORS = {
    AdapterFailure.invalid_token: SetupErrorCode.credential_rejected,
    AdapterFailure.missing_intent: SetupErrorCode.install_failed,
    AdapterFailure.missing_permission: SetupErrorCode.install_failed,
    AdapterFailure.restart_needed: SetupErrorCode.install_failed,
    AdapterFailure.adapter_offline: SetupErrorCode.provider_unreachable,
}


class DiscordSpaceTaken(DiscordSetupError, SpaceTaken):
    pass


def adapter_error(failure: AdapterFailure) -> DiscordSetupError:
    permissions = ("View Channel",) if failure is AdapterFailure.missing_permission else ()
    return DiscordSetupError(_ADAPTER_ERRORS[failure], failure.value, permissions=permissions)


def saved_app_token() -> str | None:
    from tui_gateway.discord_connector import saved_token
    return saved_token()


def profile_has_home_channel(bot: str, scope: Callable[[str], Any] | None = None) -> bool:
    from gateway.chat_install_runtime import bot_profile_scope
    from hermes_cli.config import get_env_value, read_raw_config
    with (scope or bot_profile_scope)(bot):
        configured = ((read_raw_config().get("platforms") or {}).get(PLATFORM_KEY) or {}).get("home_channel")
        return bool(configured or get_env_value(HOME_CHANNEL_ENV))


class DiscordProvider(ChatProvider):
    provider_id = "discord"
    per_bot_adapter = False
    needs_public_url = False

    def __init__(self, *, vault: VaultStore | None = None, api: DiscordApi | None = None,
                 records: DiscordRecords | None = None, routes: ProfileRoutes | None = None,
                 allowlist: OwnerAllowlist | None = None, adapter: SharedAdapter | None = None,
                 pending: PendingAccess | None = None,
                 identity: Callable[[str], BotIdentitySource] = profile_identity,
                 token_source: Callable[[], str | None] = saved_app_token,
                 has_home_channel: Callable[[str], bool] = profile_has_home_channel,
                 clock: Callable[[], float] = time.time):
        self.vault = vault or VaultStore(get_default_hermes_root() / "vault")
        self.api = api or DiscordApi()
        self.records = records or DiscordRecords()
        self.routes = routes or ProfileRoutes()
        self.allowlist = allowlist or OwnerAllowlist()
        self.adapter = adapter or SharedAdapter()
        self.access = DiscordAccess(self.allowlist.scope, pending or PendingAccess(), self.adapter)
        self._identity, self._token_source, self._clock = identity, token_source, clock
        self._has_home_channel = has_home_channel

    def capabilities(self, workspace: str | None = None) -> Capabilities:
        return DISCORD_CAPABILITIES

    def identity_projection(self, source: BotIdentitySource) -> IdentityProjection:
        name = source.display_name.strip() or source.bot
        avatar = Path(source.avatar_path) if source.avatar_path else None
        size = avatar.stat().st_size if avatar and avatar.is_file() else None
        username = webhook_name(name)
        return IdentityProjection(
            app_name=username[: DISCORD_IDENTITY_POLICY.app_name_max].strip(),
            display_name=name[: DISCORD_IDENTITY_POLICY.display_name_max].strip(), username=username,
            avatar_ref=source.avatar_path if size else None, avatar_bytes=size,
        )

    def parse_owner_identity(self, raw: str) -> str | None:
        text = raw.strip()
        mention = MENTION.fullmatch(text)
        user = mention.group(1) if mention else text
        return user if SNOWFLAKE.fullmatch(user) else None

    def authorizing_identity(self, installation: Installation) -> str | None:
        return self._owner(self._record_for(installation)[1]) or self._application_owner()

    def _application_owner(self) -> str | None:
        try:
            owner = DiscordRest(self.api, self._token()).application_owner_id()
        except (DiscordSetupError, DiscordGone) as exc:
            logger.warning("discord application owner unavailable: %s", type(exc).__name__)
            return None
        return owner if owner and SNOWFLAKE.fullmatch(owner) else None

    def adapter_env(self, installation: Installation) -> dict[str, str]:
        return {}

    def apply_owner(self, installation: Installation, owner: str) -> None:
        self.records.update_app(installation.bot, installation.workspace_id, owner_id=owner)
        added = self.allowlist.ensure(owner)
        configured = self.adapter.configure(self._token())
        status = self._with_channel(installation, self.adapter.connect(changed=added or configured))
        if status.state is not AdapterState.online:
            raise adapter_error(status.reason or AdapterFailure.adapter_offline)

    def adapter_status(self, installation: Installation) -> AdapterStatus:
        return self.adapter.status()

    def audience_access(self) -> DiscordAccess:
        return self.access

    def reconnect_adapter(self, installation: Installation) -> AdapterStatus:
        if not (token := self._token_source()):
            return failed(AdapterFailure.invalid_token)
        self.adapter.configure(token)
        return self._with_channel(installation, self.adapter.connect(changed=True))

    def _with_channel(self, installation: Installation, status: AdapterStatus) -> AdapterStatus:
        if status.state is not AdapterState.online:
            return status
        channel_id = str(self._record_for(installation)[1]["channel_id"])
        try:
            DiscordRest(self.api, self._token()).channel(channel_id)
        except DiscordSetupError as exc:
            if exc.discord_code not in (MISSING_ACCESS, MISSING_PERMISSIONS):
                raise
            return failed(AdapterFailure.missing_permission)
        return status

    def install_in_place(self, state: SetupState) -> Installation:
        token = self._token()
        rest = DiscordRest(self.api, token)
        guild_id = self._guild_for(rest, state.workspace)
        return self._ensure(rest, state.bot, guild_id)

    def new_install_config(self, installation: Installation, owner: str) -> dict[str, Any]:
        from gateway.config import HomeChannel, Platform
        if self._has_home_channel(installation.bot):
            return {}
        record = self._record_for(installation)[1]
        home = HomeChannel(platform=Platform.DISCORD, chat_id=str(record["channel_id"]),
                           name=self.identity_projection(self._identity(installation.bot)).display_name,
                           user_id=owner, scope_id=installation.workspace_id)
        return {"platforms": {self.provider_id: {"home_channel": home.to_dict()}}}

    def update_identity(self, installation: Installation) -> IdentityUpdate:
        rest = DiscordRest(self.api, self._token())
        self._ensure(rest, installation.bot, installation.workspace_id)
        projection = self.identity_projection(self._identity(installation.bot))
        return IdentityUpdate(IdentityUpdateOutcome.updated, projection, _NO_ACTION)

    def store_icon(self, bot: str, png: bytes) -> None:
        store_icon(bot, png)

    def _token(self) -> str:
        token = self._token_source()
        if not token:
            raise DiscordSetupError(SetupErrorCode.credential_rejected, NO_TOKEN)
        return token

    @staticmethod
    def _guild_for(rest: DiscordRest, workspace: str) -> str:
        if workspace:
            if not SNOWFLAKE.fullmatch(workspace):
                raise DiscordSetupError(SetupErrorCode.install_failed, "bad_server_id")
            return workspace
        guilds = rest.guilds()
        if not guilds:
            raise DiscordSetupError(SetupErrorCode.allow_denied, BOT_NOT_IN_SERVER)
        if len(guilds) > 1:
            raise DiscordSetupError(SetupErrorCode.install_failed, "choose_server")
        return str(guilds[0]["id"])

    def _ensure(self, rest: DiscordRest, bot: str, guild_id: str) -> Installation:
        bot_id = str(rest.me()["id"])
        guild = self._guild(rest, guild_id)
        if not rest.message_content_enabled():
            raise DiscordSetupError(SetupErrorCode.install_failed, MISSING_INTENT)
        if missing := rest.missing_permissions(guild_id, bot_id):
            raise DiscordSetupError(SetupErrorCode.install_failed, MISSING_PERMISSION, permissions=tuple(missing))
        source = self._identity(bot)
        projection = self.identity_projection(source)
        avatar = avatar_data_uri(projection.avatar_ref)
        record = self.records.app(bot, guild_id)
        channel_id = self._ensure_channel(rest, bot, guild_id, record, projection)
        self.records.update_app(bot, guild_id, guild_id=guild_id, guild_name=str(guild.get("name") or guild_id),
                                channel_id=channel_id)
        webhook_id, item_id, avatar_url = self._ensure_webhook(rest, bot, channel_id, record, projection, avatar)
        self.records.update_app(bot, guild_id, webhook_id=webhook_id, webhook_item_id=item_id,
                                webhook_name=projection.username, webhook_avatar_url=avatar_url)
        extras = [c for c in record.get("extra_channel_ids", []) if c != channel_id]
        self._route(bot, [channel_id, *extras], record.get("channel_id"))
        for extra in extras:
            self._heal_space_webhook(rest, bot, guild_id, extra, projection, avatar)
        now = self._clock()
        self.records.update_app(
            bot, guild_id, guild_id=guild_id, guild_name=str(guild.get("name") or guild_id), channel_id=channel_id,
            webhook_id=webhook_id, webhook_item_id=item_id, extra_channel_ids=extras, owner_id=self._owner(record),
            installation_id=f"discord-{guild_id}-{bot}", installed_at=record.get("installed_at", now), updated_at=now)
        logger.info("discord bot %s installed in server %s channel %s", bot, guild_id, channel_id)
        return self._installation(bot, self.records.app(bot, guild_id))

    @staticmethod
    def _guild(rest: DiscordRest, guild_id: str) -> dict[str, Any]:
        try:
            return rest.guild(guild_id)
        except DiscordGone:
            raise DiscordSetupError(SetupErrorCode.allow_denied, BOT_NOT_IN_SERVER) from None

    def _owner(self, record: dict[str, Any]) -> str:
        return (self.allowlist.users() or [str(record.get("owner_id") or "")])[0]

    def _ensure_channel(self, rest: DiscordRest, bot: str, guild_id: str, record: dict[str, Any],
                        projection: IdentityProjection) -> str:
        channels = rest.channels(guild_id)
        known = {str(c["id"]) for c in channels if c.get("type") == GUILD_TEXT}
        if record.get("channel_id") in known:
            return str(record["channel_id"])
        taken = {str(c.get("name")) for c in channels}
        parent = self._category(rest, guild_id, channels)
        created = rest.create_channel(guild_id, {
            "name": unique_channel_name(projection.display_name, taken), "type": GUILD_TEXT, "parent_id": parent,
            "topic": f"{projection.display_name} on Pal"})
        return str(created["id"])

    @staticmethod
    def _category(rest: DiscordRest, guild_id: str, channels: list[dict[str, Any]]) -> str:
        found = next((c for c in channels if c.get("type") == GUILD_CATEGORY
                      and str(c.get("name", "")).lower() == CATEGORY_NAME.lower()), None)
        if found is not None:
            return str(found["id"])
        return str(rest.create_channel(guild_id, {"name": CATEGORY_NAME, "type": GUILD_CATEGORY})["id"])

    def _ensure_webhook(self, rest: DiscordRest, bot: str, channel_id: str, record: dict[str, Any],
                        projection: IdentityProjection, avatar: str | None) -> tuple[str, str, str | None]:
        webhook_id, item_id = record.get("webhook_id"), record.get("webhook_item_id")
        if webhook_id and item_id and self._secret_on_file(item_id):
            try:
                live = rest.webhook(webhook_id)
            except DiscordGone:
                live = None
            if live is not None and str(live.get("channel_id")) == channel_id:
                edited = rest.edit_webhook(webhook_id, projection.username, avatar)
                return webhook_id, item_id, webhook_avatar_url({**live, **edited, "id": webhook_id})
        self._drop_webhook(rest, webhook_id, item_id)
        created = rest.create_webhook(channel_id, projection.username, avatar)
        item = self.vault.add_item("api_key", f"Discord webhook for {bot}", {"api_key": webhook_url(created)})
        return str(created["id"]), item.id, webhook_avatar_url(created)

    def ensure_space_webhook(self, bot: str, guild_id: str, channel_id: str) -> None:
        projection = self.identity_projection(self._identity(bot))
        self._ensure_space_webhook(DiscordRest(self.api, self._token()), bot, guild_id, channel_id, projection,
                                   avatar_data_uri(projection.avatar_ref))

    def _ensure_space_webhook(self, rest: DiscordRest, bot: str, guild_id: str, channel_id: str,
                              projection: IdentityProjection, avatar: str | None) -> None:
        known = (self.records.app(bot, guild_id).get("space_webhooks") or {}).get(channel_id, {})
        webhook_id, item_id, _ = self._ensure_webhook(rest, bot, channel_id, known, projection, avatar)
        self.records.set_space_webhook(bot, guild_id, channel_id, {"webhook_id": webhook_id, "webhook_item_id": item_id})

    def _heal_space_webhook(self, rest: DiscordRest, bot: str, guild_id: str, channel_id: str,
                            projection: IdentityProjection, avatar: str | None) -> None:
        try:
            self._ensure_space_webhook(rest, bot, guild_id, channel_id, projection, avatar)
        except (DiscordGone, DiscordSetupError) as exc:
            logger.warning("discord webhook for bot %s in channel %s not ready: %s", bot, channel_id,
                           type(exc).__name__)

    def _drop_webhook(self, rest: DiscordRest, webhook_id: str | None, item_id: str | None) -> None:
        if webhook_id:
            try:
                rest.delete_webhook(webhook_id)
            except DiscordGone:
                pass
        if item_id:
            self.vault.remove_item(item_id)

    def _route(self, bot: str, channels: list[str], previous_home: str | None) -> None:
        changed = False
        try:
            for channel_id in channels:
                changed = self.routes.set(bot, channel_id) or changed
        except RouteConflict:
            raise DiscordSpaceTaken(SetupErrorCode.install_failed, "route_conflict") from None
        if previous_home and previous_home != channels[0]:
            changed = self.routes.remove(bot, previous_home) or changed
        if changed:
            self.routes.apply_live()

    def _secret_on_file(self, item_id: str) -> bool:
        try:
            return bool(self.vault.resolve_secret(item_id).get("api_key"))
        except VaultError:
            return False

    def _installation(self, bot: str, record: dict[str, Any]) -> Installation:
        return Installation(
            id=record["installation_id"], provider_id=self.provider_id, bot=bot, workspace_id=record["guild_id"],
            workspace_name=record["guild_name"], status=InstallationStatus.active, created_at=record["installed_at"],
            updated_at=record["updated_at"], vault_item_ids=[record["webhook_item_id"]])

    def _record_for(self, installation: Installation) -> tuple[str, dict[str, Any]]:
        guild_id, record = self.records.app_by_installation(installation.id)
        if record is None or not record.get("webhook_id"):
            raise DiscordSetupError(SetupErrorCode.install_failed, "no_record")
        return guild_id, record

    def list_spaces(self, installation: Installation) -> list[SpaceRef]:
        _, record = self._record_for(installation)
        mine = self._joined(installation.bot, record)
        channels = DiscordRest(self.api, self._token()).channels(installation.workspace_id)
        return [SpaceRef(id=str(c["id"]), name=str(c.get("name", "")), kind=SpaceKind.public, joined=str(c["id"]) in mine)
                for c in channels if c.get("type") == GUILD_TEXT]

    def access_names(self, installation: Installation) -> tuple[dict[str, str], dict[str, str]]:
        rest = DiscordRest(self.api, self._token())
        roles: dict[str, str] = {}
        channels: dict[str, str] = {}
        for guild in rest.guilds():
            guild_id = str(guild["id"])
            try:
                roles.update({str(role["id"]): str(role["name"]) for role in rest.roles(guild_id) if role.get("name")})
                channels.update({str(c["id"]): str(c["name"]) for c in rest.channels(guild_id) if c.get("name")})
            except DiscordGone:
                logger.info("discord names unavailable for one server")
            except DiscordSetupError as exc:
                if exc.code is not SetupErrorCode.allow_denied:
                    raise
                logger.info("discord names unavailable for one server")
        return roles, channels

    def joined_space_ids(self, installation: Installation) -> frozenset[str]:
        _, record = self._record_for(installation)
        return self._joined(installation.bot, record)

    def _joined(self, bot: str, record: dict[str, Any]) -> frozenset[str]:
        recorded = (str(record["channel_id"]), *map(str, record.get("extra_channel_ids", [])))
        return frozenset(recorded) | self.routes.channels_of(bot)

    def join_space(self, installation: Installation, space_id: str) -> SpaceJoin:
        with _SPACES_LOCK:
            return self._join_space(installation, space_id)

    def _join_space(self, installation: Installation, space_id: str) -> SpaceJoin:
        guild_id, record = self._record_for(installation)
        mine = [record["channel_id"], *record.get("extra_channel_ids", [])]
        if space_id in mine:
            self._route(installation.bot, [space_id], None)
            return SpaceJoin(SpaceJoinOutcome.already_joined, _NO_ACTION)
        visible = {str(c["id"]) for c in DiscordRest(self.api, self._token()).channels(guild_id) if c.get("type") == GUILD_TEXT}
        if space_id not in visible:
            return SpaceJoin(SpaceJoinOutcome.needs_invite, _NEEDS_ACCESS)
        self._route(installation.bot, [*mine, space_id], None)
        self.records.update_app(installation.bot, guild_id, extra_channel_ids=[*record.get("extra_channel_ids", []), space_id])
        projection = self.identity_projection(self._identity(installation.bot))
        self._heal_space_webhook(DiscordRest(self.api, self._token()), installation.bot, guild_id, space_id, projection,
                                 avatar_data_uri(projection.avatar_ref))
        return SpaceJoin(SpaceJoinOutcome.joined, _NO_ACTION)

    def leave_space(self, installation: Installation, space_id: str) -> SpaceLeaveOutcome:
        with _SPACES_LOCK:
            return self._leave_space(installation, space_id)

    def _leave_space(self, installation: Installation, space_id: str) -> SpaceLeaveOutcome:
        guild_id, record = self._record_for(installation)
        extras = list(record.get("extra_channel_ids", []))
        if space_id == record["channel_id"] or space_id not in self._joined(installation.bot, record):
            return SpaceLeaveOutcome.not_member
        self._drop_space_webhook(installation.bot, guild_id, record, space_id)
        if self.routes.remove(installation.bot, space_id):
            self.routes.apply_live()
        self.records.update_app(installation.bot, guild_id, extra_channel_ids=[c for c in extras if c != space_id])
        return SpaceLeaveOutcome.left

    def _drop_space_webhook(self, bot: str, guild_id: str, record: dict[str, Any], channel_id: str) -> None:
        known = (record.get("space_webhooks") or {}).get(channel_id)
        if not known:
            return
        self._delete_remote_webhook(known["webhook_id"])
        self.vault.remove_item(known["webhook_item_id"])
        self.records.set_space_webhook(bot, guild_id, channel_id, None)

    def revoke(self, installation: Installation) -> None:
        guild_id, record = self.records.app_by_installation(installation.id)
        if record is None or not record.get("webhook_id"):
            return
        self._delete_remote_webhook(record["webhook_id"])
        for channel_id in list(record.get("space_webhooks") or {}):
            self._drop_space_webhook(installation.bot, guild_id, record, channel_id)
        removed = [self.routes.remove(installation.bot, c) for c in [record["channel_id"], *record.get("extra_channel_ids", [])]]
        removed.append(self.routes.clear_direct_for(installation.bot))
        if any(removed):
            self.routes.apply_live()
        self.vault.remove_item(record["webhook_item_id"])
        self.records.update_app(installation.bot, guild_id, webhook_id="", webhook_item_id="", extra_channel_ids=[],
                                updated_at=self._clock())
        logger.info("discord bot %s revoked; its channel %s stays", installation.bot, record["channel_id"])

    def _delete_remote_webhook(self, webhook_id: str) -> None:
        if not (token := self._token_source()):
            logger.warning("discord webhook %s not deleted: no saved bot token", webhook_id)
            return
        try:
            DiscordRest(self.api, token).delete_webhook(webhook_id)
        except DiscordGone:
            return
        except DiscordSetupError as exc:
            if exc.code is SetupErrorCode.provider_unreachable:
                raise
            logger.warning("discord webhook %s not deleted: %s", webhook_id, exc.code.value)
