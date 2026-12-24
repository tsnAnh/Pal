from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Optional

from gateway.audience import Audience, SenderFacts

try:
    import discord
except ImportError:
    discord = None

logger = logging.getLogger(__name__)

FENCED_PLACE_SLASH_COMMANDS: frozenset[str] = frozenset({"pal-scope"})
OWNER_ANYWHERE_SLASH_COMMANDS: frozenset[str] = frozenset({"pal-scope"})


@dataclass(frozen=True)
class ChannelGate:
    admitted: bool
    place: Any
    channel_keys: frozenset[str] = field(default_factory=frozenset)
    is_free_channel: bool = False
    in_bot_thread: bool = False
    voice_linked: bool = False


def _is_private(channel: Any, guild: Any) -> bool:
    return isinstance(channel, discord.DMChannel) or guild is None


def _command_name(interaction: Any) -> str:
    command = getattr(interaction, "command", None)
    name = getattr(command, "qualified_name", None) or getattr(command, "name", None)
    if not name:
        data = getattr(interaction, "data", None)
        name = data.get("name") if isinstance(data, dict) else None
    return str(name or "").split(" ", 1)[0]


class DiscordThreadFence:
    def __init__(self, adapter: Any):
        self._adapter = adapter
        self._raw: Any = None
        self._scopes: Any = None

    def scopes(self) -> Any:
        extra = getattr(getattr(self._adapter, "config", None), "extra", None)
        raw = extra.get("threads") if isinstance(extra, dict) else None
        if self._scopes is None or raw is not self._raw:
            self._raw, self._scopes = raw, self._adapter._bots().thread_scopes(raw)
        return self._scopes

    def place_of(self, channel: Any, guild: Any, channel_id: Any = None) -> Any:
        if guild is None or isinstance(channel, discord.DMChannel):
            return self.scopes().place(None)
        channel_id = getattr(channel, "id", None) if channel_id is None else channel_id
        parent_id = self._adapter._get_parent_channel_id(channel) if channel is not None else None
        return self.scopes().place(None if channel_id is None else str(channel_id), parent_id)

    def place_of_message(self, message: Any) -> Any:
        return self.place_of(message.channel, getattr(message, "guild", None))

    def place_of_interaction(self, interaction: Any) -> Any:
        return self.place_of(getattr(interaction, "channel", None), getattr(interaction, "guild", None),
                             getattr(interaction, "channel_id", None))

    def active_thread_ids(self) -> frozenset[str]:
        return self.scopes().active_thread_ids()

    def display_overrides(self, chat_id: str, thread_id: Optional[str] = None) -> dict[str, Any]:
        place = self.scopes().place(thread_id or chat_id)
        return place.scope.outputs.display_overrides() if place.active else {}

    def owner_admits(self, user_id: Any) -> bool:
        try:
            return str(user_id) in self._adapter._bots().owner_ids()
        except Exception as exc:  # health: allow BLE001 -- unreadable Pal records refuse an owner-only thread instead of opening it
            logger.warning("discord owner ids unreadable (%s); owner-only thread refused", type(exc).__name__)
            return False

    def admit_human(self, message: Any, place: Any) -> tuple[bool, bool]:
        adapter, author = self._adapter, message.author
        guild = getattr(message, "guild", None)
        is_dm = _is_private(message.channel, guild)
        user_id = str(author.id)
        if place.active and place.scope.owner_only:
            admitted = self.owner_admits(user_id)
            return admitted, admitted and adapter._role_grants(user_id, author, guild=guild, is_dm=is_dm)
        channel_ids = None if is_dm else self._channel_ids(message.channel)
        if adapter._is_allowed_user(user_id, author, guild=guild, is_dm=is_dm, channel_ids=channel_ids):
            return True, adapter._role_grants(user_id, author, guild=guild, is_dm=is_dm)
        if place.active and place.scope.open_to_everyone:
            return True, False
        adapter._warn_if_fail_closed_default()
        adapter._note_stranger(message, is_dm=is_dm)
        return False, False

    def admits_automated(self, place: Any) -> bool:
        return not (place.active and place.scope.owner_only)

    def exempts_unaddressed(self, message: Any, place: Any) -> bool:
        if place.active:
            return not place.scope.require_mention
        adapter = self._adapter
        if adapter._in_bot_thread(message):
            return True
        parent_id = getattr(message.channel, "parent_id", None)
        return adapter._discord_is_free_channel(message, str(parent_id) if parent_id else None)

    def recovered_message_addressed(self, message: Any) -> bool:
        adapter = self._adapter
        place = self.place_of_message(message)
        mentioned = adapter._self_is_explicitly_mentioned(message)
        if place.fenced or place.active:
            return place.active and (mentioned or not place.scope.require_mention)
        parent_id = adapter._get_parent_channel_id(message.channel)
        return adapter._discord_message_settings(message).values.enabled and (
            mentioned or adapter._discord_is_free_channel(message, parent_id) or adapter._in_bot_thread(message))

    def channel_gate(self, message: Any, parent_channel_id: Optional[str], mention_prefix: bool, settings: Any) -> ChannelGate:
        adapter = self._adapter
        place = self.place_of_message(message)
        if isinstance(message.channel, discord.DMChannel):
            return ChannelGate(True, place)
        keys = frozenset(adapter._discord_channel_keys(message, parent_channel_id))
        if place.fenced or not (place.active or settings.values.enabled):
            logger.debug("[%s] Ignoring message in a channel that is fenced or not enabled: %s", adapter.name, keys)
            return ChannelGate(False, place, keys)
        ignored = adapter._get_ignored_channels()
        if "*" in ignored or keys & ignored:
            logger.debug("[%s] Ignoring message in ignored channel: %s", adapter.name, keys)
            return ChannelGate(False, place, keys)
        voice_linked = str(message.channel.id) in {str(ch_id) for ch_id in adapter._voice_text_channels.values()}
        if place.active:
            free, in_bot_thread = not place.scope.require_mention, False
        else:
            free = adapter._discord_settings_free(settings) or bool(keys & adapter._home_channel_ids()) or voice_linked
            in_bot_thread = adapter._in_bot_thread(message)
        addressed = free or in_bot_thread or mention_prefix or adapter._self_is_explicitly_mentioned(message) or (
            adapter._is_bot_tag_debounce_continuation(message))
        return ChannelGate(addressed, place, keys, free, in_bot_thread, voice_linked)

    def stamp_member(self, source: Any, message: Any, gate: ChannelGate) -> None:
        place = gate.place
        if not (place.active and place.scope.open_to_everyone) or getattr(source, "is_bot", False):
            return
        adapter, author = self._adapter, message.author
        guild = getattr(message, "guild", None)
        user_id = str(author.id)
        if adapter._is_allowed_user(user_id, author, guild=guild, is_dm=False,
                                    channel_ids=self._channel_ids(message.channel)):
            return
        guild_id = str(getattr(guild, "id", "") or "")
        source.audience = Audience.MEMBER
        source._sender_facts = SenderFacts(
            user_id=user_id, scope_id=guild_id,
            same_scope=bool(guild_id) and place.scope.guild_id in ("", guild_id),
            is_bot=False, is_restricted=False,
            display_name=str(getattr(author, "display_name", None) or getattr(author, "name", "") or user_id))

    def slash_refusal(self, interaction: Any, place: Any) -> Optional[str]:
        if place.fenced and _command_name(interaction) not in FENCED_PLACE_SLASH_COMMANDS:
            return "fenced by discord.threads"
        return None

    def owner_anywhere(self, interaction: Any) -> bool:
        return _command_name(interaction) in OWNER_ANYWHERE_SLASH_COMMANDS and self.owner_admits(
            getattr(getattr(interaction, "user", None), "id", ""))

    def slash_owner_verdict(self, interaction: Any, place: Any) -> Optional[tuple[bool, Optional[str]]]:
        if not (place.active and place.scope.owner_only):
            return None
        if self.owner_admits(getattr(getattr(interaction, "user", None), "id", "")):
            return True, None
        return False, "thread is owner-only"

    def refuses_click(self, interaction: Any) -> bool:
        self._adapter._refresh_live_gates()
        place = self.place_of_interaction(interaction)
        if place.fenced:
            return True
        return place.active and place.scope.owner_only and not self.owner_admits(
            getattr(getattr(interaction, "user", None), "id", ""))

    def _channel_ids(self, channel: Any) -> set[str]:
        ids = {str(channel.id)}
        parent_id = self._adapter._get_parent_channel_id(channel)
        if parent_id:
            ids.add(parent_id)
        return ids
