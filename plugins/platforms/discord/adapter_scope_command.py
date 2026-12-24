from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

try:
    import discord
except ImportError:
    discord = None

logger = logging.getLogger(__name__)

NAME = "pal-scope"
NOT_OWNER = "Only the owner can use /pal-scope."
NOT_A_THREAD = "Use /pal-scope inside a thread in a server."
NOT_SAVED = "I couldn't save that. Try again in a moment."
NOT_LISTED = "This thread isn't listed. Add it first with /pal-scope add."
WHO_CHOICES = (("only me", "owner"), ("people I allowed", "allowed"), ("everyone", "everyone"))
WHO_SHOWN = {"owner": "only you", "allowed": "people you allowed", "everyone": "everyone"}
OUTPUT_LABELS = (("tool_progress", "Tool progress"), ("interim", "Progress messages"), ("status", "Status updates"),
                 ("warnings", "Warnings"))
OPTION_KEYS = {"replies": "replies", "mention": "require_mention", "who": "audience", "tool_progress": "tool_progress",
               "interim": "interim", "status": "status", "warnings": "warnings"}


@dataclass(frozen=True)
class Here:
    thread_id: str
    parent_id: str
    guild_id: str
    name: str
    parent_name: str
    channel: Any = field(default=None, compare=False)

    @property
    def where(self) -> str:
        return f"#{self.parent_name}" if self.parent_name else "this channel"


def _on(flag: bool) -> str:
    return "on" if flag else "off"


def _settings(scope: Any) -> str:
    lines = [f"Replies: {_on(scope.replies)}", f"Needs a mention: {'yes' if scope.require_mention else 'no'}",
             f"Who can talk: {WHO_SHOWN[scope.audience.value]}"]
    lines += [f"{label}: {_on(getattr(scope.outputs, key))}" for key, label in OUTPUT_LABELS]
    return "\n".join(lines)


def _listed_under(scopes: Any, parent_id: str) -> int:
    return sum(1 for scope in scopes.by_thread.values() if scope.parent_id == parent_id)


def _count(count: int, here: Here) -> str:
    if count == 0:
        return f"No listed threads in {here.where}, so Pal isn't limited there."
    return f"{count} listed thread{'' if count == 1 else 's'} in {here.where}."


class PalScopeCommand:
    def __init__(self, adapter: Any):
        self._adapter = adapter

    def register(self, tree: Any) -> None:
        commands = discord.app_commands
        group = commands.Group(name=NAME, description="Choose the threads Pal talks in")

        async def _add(interaction: discord.Interaction):
            await self.add(interaction)

        async def _remove(interaction: discord.Interaction):
            await self.remove(interaction)

        async def _show(interaction: discord.Interaction):
            await self.show(interaction)

        @commands.describe(
            replies="Pal answers in this thread", mention="People must mention Pal to get an answer",
            who="Who Pal answers here", tool_progress="Show tool progress", interim="Show progress messages",
            status="Show status updates", warnings="Show warnings")
        @commands.choices(who=[commands.Choice(name=name, value=value) for name, value in WHO_CHOICES])
        async def _set(interaction: discord.Interaction, replies: bool | None = None, mention: bool | None = None,
                       who: str | None = None, tool_progress: bool | None = None, interim: bool | None = None,
                       status: bool | None = None, warnings: bool | None = None):
            await self.update(interaction, replies=replies, mention=mention, who=who, tool_progress=tool_progress,
                              interim=interim, status=status, warnings=warnings)

        for name, description, callback in (
            ("add", "Make Pal talk only in this thread inside its channel", _add),
            ("remove", "Stop limiting Pal to this thread", _remove),
            ("show", "Show how Pal behaves in this thread", _show),
            ("set", "Change how Pal behaves in this thread", _set),
        ):
            group.add_command(commands.Command(name=name, description=description, callback=callback, parent=group))
        tree.add_command(group)

    async def add(self, interaction: Any) -> None:
        await self._run(interaction, self._add_and_say_who)

    async def remove(self, interaction: Any) -> None:
        await self._run(interaction, self._remove)

    async def show(self, interaction: Any) -> None:
        await self._run(interaction, self._show_and_say_who)

    async def update(self, interaction: Any, **options: Any) -> None:
        changes = {OPTION_KEYS[key]: value for key, value in options.items() if value is not None}
        await self._run(interaction, lambda here: self._update(here, changes))

    def _store(self) -> Any:
        return self._adapter._bots().listed_threads

    async def _run(self, interaction: Any, action: Callable[[Here], Awaitable[str]]) -> None:
        adapter = self._adapter
        if not await adapter._check_slash_authorization(interaction, f"/{NAME}"):
            return
        user_id = getattr(getattr(interaction, "user", None), "id", "")
        if not await asyncio.to_thread(adapter._thread_fence().owner_admits, user_id):
            await self._reply(interaction, NOT_OWNER)
            return
        here = self._here(interaction)
        if here is None:
            await self._reply(interaction, NOT_A_THREAD)
            return
        try:
            text = await action(here)
        except Exception as exc:  # health: allow BLE001 -- the owner gets a plain failure; only the exception type is logged
            logger.warning("[%s] /%s failed (%s)", adapter.name, NAME, type(exc).__name__)
            text = NOT_SAVED
        await self._reply(interaction, text)

    def _here(self, interaction: Any) -> Here | None:
        channel = getattr(interaction, "channel", None)
        guild_id = getattr(interaction, "guild_id", None)
        if guild_id is None or not isinstance(channel, discord.Thread):
            return None
        parent_id = self._adapter._get_parent_channel_id(channel)
        if not parent_id:
            return None
        return Here(str(channel.id), parent_id, str(guild_id), str(getattr(channel, "name", "") or ""),
                    str(getattr(getattr(channel, "parent", None), "name", "") or ""), channel)

    def _answering(self, here: Here) -> str:
        bots = self._adapter._bots()
        bot = bots.answering_bot(here.thread_id, here.parent_id, here.guild_id)
        line = f"{bots.bot_display_name(bot)} answers here."
        missing = self._adapter._missing_post_permissions(here.channel)
        if not missing:
            return line
        fix = f"give the Discord bot {' and '.join(missing)} in {here.where}."
        if bots.has_webhook(here.parent_id):
            return f"{line} Replies post, but the typing indicator won't show: {fix}"
        return f"{line} It can't post in this thread: {fix}"

    async def _with_answering(self, here: Here, text: str) -> str:
        try:
            return f"{text}\n{await asyncio.to_thread(self._answering, here)}"
        except Exception as exc:  # health: allow BLE001 -- the command already ran; only the extra line is lost
            logger.warning("[%s] /%s could not name the answering bot (%s)", self._adapter.name, NAME, type(exc).__name__)
            return text

    async def _add_and_say_who(self, here: Here) -> str:
        return await self._with_answering(here, await self._add(here))

    async def _show_and_say_who(self, here: Here) -> str:
        return await self._with_answering(here, await self._show(here))

    async def _add(self, here: Here) -> str:
        store = self._store()
        added = await asyncio.to_thread(store.add, here.thread_id, here.parent_id, here.guild_id, here.name,
                                        here.parent_name)
        if not added:
            return f"This thread is already listed in {here.where}. See its settings with /pal-scope show."
        listed = _listed_under(await asyncio.to_thread(store.read), here.parent_id)
        if listed > 1:
            return f"Pal now talks in this thread too. In {here.where} it only talks in the {listed} listed threads."
        return (f"Pal now only talks in this thread inside {here.where}. "
                "Other threads there and the channel itself are ignored.")

    async def _remove(self, here: Here) -> str:
        remaining = await asyncio.to_thread(self._store().remove, here.thread_id)
        if remaining is None:
            return "This thread isn't listed, so there is nothing to remove."
        left = _listed_under(remaining, here.parent_id)
        if left == 0:
            return f"This thread is no longer listed, and {here.where} is no longer limited. Pal talks there as before."
        return (f"This thread is no longer listed, so Pal ignores it now. In {here.where} it only talks in the "
                f"{left} listed thread{'' if left == 1 else 's'}.")

    async def _show(self, here: Here) -> str:
        scopes = await asyncio.to_thread(self._store().read)
        scope = scopes.thread(here.thread_id)
        head = "This thread isn't listed." if scope is None else f"This thread is listed.\n{_settings(scope)}"
        return f"{head}\n{_count(_listed_under(scopes, here.parent_id), here)}"

    async def _update(self, here: Here, changes: dict[str, Any]) -> str:
        scope = await asyncio.to_thread(self._store().update, here.thread_id, changes)
        if scope is None:
            return NOT_LISTED
        return f"Settings for this thread:\n{_settings(scope)}"

    @staticmethod
    async def _reply(interaction: Any, text: str) -> None:
        try:
            await interaction.response.send_message(text, ephemeral=True)
        except Exception as exc:  # health: allow BLE001 -- the interaction may already be answered or expired
            logger.debug("/%s reply not delivered: %s", NAME, type(exc).__name__)
