"""Per-channel settings for the Discord adapter: one resolver call per inbound message or interaction."""
from __future__ import annotations

from typing import Any, Callable, Optional

from gateway.channel_settings.resolver import store_for
from gateway.channel_settings.types import Channel, Defaults, Effective, Mode


class DiscordChannelSettingsMixin:
    _client: Any
    _get_parent_channel_id: Callable[[Any], Optional[str]]
    resolve_channel_settings: Callable[..., Effective]
    channel_settings_home: Callable[[], Any]

    def _discord_channel_settings(
        self, channel: Any, guild_id: Any, parent_id: Optional[str] = None,
    ) -> Effective:
        name = str(getattr(channel, "name", "") or "").strip()
        aliases = tuple(alias for alias in (parent_id, name, f"#{name}" if name else "") if alias)
        return self.resolve_channel_settings(
            "discord", str(guild_id) if guild_id else "", str(getattr(channel, "id", "")), aliases)

    @staticmethod
    def _discord_settings_free(settings: Effective) -> bool:
        return settings.values.mode is Mode.FREE

    def _discord_message_settings(self, message: Any) -> Effective:
        channel = message.channel
        return self._discord_channel_settings(
            channel, getattr(getattr(message, "guild", None), "id", None), self._get_parent_channel_id(channel))

    def _discord_channel_ids_allowed(self, guild_id: Any, channel_ids: set[str]) -> bool:
        """A channel the owner enabled one by one on a profile whose default is off authorizes anyone in it."""
        if not channel_ids:
            return False
        for channel_id in sorted(channel_ids):
            settings = self.resolve_channel_settings(
                "discord", str(guild_id) if guild_id else "", channel_id)
            if settings.values.enabled and isinstance(settings.sources.get("enabled"), Channel):
                return store_for(self.channel_settings_home()).get(Defaults("discord")).enabled is False
        return False

    def _discord_channel_allowlist_active(self) -> bool:
        return bool(self._discord_enabled_channel_ids()) and (
            store_for(self.channel_settings_home()).get(Defaults("discord")).enabled is False)

    def _discord_enabled_channel_ids(self) -> set[str]:
        """Channels the store enables or frees by id, for the missed-message scan."""
        store = store_for(self.channel_settings_home())
        found: set[str] = set()
        for scope, settings in store.records().items():
            if isinstance(scope, Channel) and scope.platform == "discord" and (
                settings.enabled or settings.mode is Mode.FREE
            ):
                found.add(scope.channel_id)
        return found

    def _discord_guild_of_channel(self, channel_id: str) -> Optional[str]:
        client = getattr(self, "_client", None)
        try:
            channel = client.get_channel(int(channel_id)) if client is not None else None
        except (TypeError, ValueError):
            return None
        guild_id = getattr(getattr(channel, "guild", None), "id", None)
        return str(guild_id) if guild_id else None

    def _resolve_channel_settings_for_id(
        self, channel_id: str, parent_id: Optional[str], guild_id: Optional[str],
    ) -> Effective:
        guild = guild_id or self._discord_guild_of_channel(channel_id) or ""
        return self.resolve_channel_settings("discord", guild, channel_id, (parent_id,) if parent_id else ())

    def _resolve_channel_skills(
        self, channel_id: str, parent_id: Optional[str] = None, guild_id: Optional[str] = None,
    ) -> Optional[list[str]]:
        return list(self._resolve_channel_settings_for_id(channel_id, parent_id, guild_id).values.skills or ()) or None

    def _resolve_channel_prompt(
        self, channel_id: str, parent_id: Optional[str] = None, guild_id: Optional[str] = None,
    ) -> Optional[str]:
        return self._resolve_channel_settings_for_id(channel_id, parent_id, guild_id).values.instructions or None
