from __future__ import annotations

import logging
import re
from typing import Any, Optional

from gateway.approval_actor import clarify_refusal
from gateway.platforms.base import SendResult, utf16_len
from gateway.platforms.helpers import bounded_put, numbered_clarify_choices
from approval.clarify_gateway import (
    SKIPPED, get_clarify_timeout, get_pending, mark_awaiting_text, resolve_gateway_clarify)

logger = logging.getLogger("plugins.platforms.discord.adapter")

_ELLIPSIS = "…"
_MODAL_TITLE_LIMIT = _MODAL_LABEL_LIMIT = 45
_MODAL_DESCRIPTION_LIMIT = 100
_FOOTER_LIMIT = 2048
_CHOICES_MAX = 23


def build_clarify_choice_view(discord, base):
    from plugins.platforms.discord.adapter import (
        _DISCORD_BUTTON_LABEL_LIMIT, _prefix_within_utf16_limit, _t_discord, _unauthorized, t)

    class ClarifyChoiceView(base):
        """One button per clarify choice (max 23) plus ``✏️ Other`` and Skip.
        Single-use: an answer disables all buttons."""

        def __init__(self, choices: list[str], clarify_id: str, allowed_user_ids: set, allowed_role_ids: Optional[set] = None):
            wait = get_clarify_timeout()
            super().__init__(allowed_user_ids, allowed_role_ids, timeout=wait if wait > 0 else None)
            self.choices = list(choices)[:_CHOICES_MAX]
            self.clarify_id = clarify_id
            self.awaiting_typed = False
            for index, choice in enumerate(self.choices):
                button = discord.ui.Button(
                    label=self._button_label(index, choice), style=discord.ButtonStyle.primary,
                    custom_id=f"clarify:{clarify_id}:{index}",
                )
                button.callback = self._make_choice_callback(index, choice)
                self.add_item(button)
            for key, suffix, callback in (("platform.discord.prompt.other", "other", self._on_other),
                                          ("platform.shared.clarify.skip", "skip", self._on_skip)):
                button = discord.ui.Button(
                    label=_t_discord(key, _DISCORD_BUTTON_LABEL_LIMIT), style=discord.ButtonStyle.secondary,
                    custom_id=f"clarify:{clarify_id}:{suffix}",
                )
                button.callback = callback
                self.add_item(button)

        @staticmethod
        def _button_label(index: int, choice: str) -> str:
            """``"N. <choice>"`` within Discord's 80-char (UTF-16) label cap.
            Mobile wraps early, so long choices cut at a word boundary in the trailing half, else a
            soft boundary (``- , . )``, inclusive), else hard."""
            prefix = f"{index + 1}. "
            budget = _DISCORD_BUTTON_LABEL_LIMIT - utf16_len(prefix)
            if utf16_len(choice) <= budget:
                return f"{prefix}{choice}"
            truncated = _prefix_within_utf16_limit(choice, max(0, budget - utf16_len(_ELLIPSIS))).rstrip()
            cut_at = -1
            space = truncated.rfind(" ")
            if space >= len(truncated) // 2:
                cut_at = space
            if cut_at < 0:
                latest_soft = max((truncated.rfind(s) for s in ("-", ",", ".", ")")), default=-1)
                if latest_soft >= len(truncated) // 2:
                    cut_at = latest_soft + 1
            if cut_at > 0:
                truncated = truncated[:cut_at]
            return f"{prefix}{truncated.rstrip() + _ELLIPSIS}"

        def _make_choice_callback(self, index: int, choice: str):
            async def _callback(interaction: discord.Interaction):
                await self._resolve_choice(interaction, index, choice)
            return _callback

        async def _admit(self, interaction: discord.Interaction) -> bool:
            return await self._gate(
                interaction, resolved_msg=t("platform.discord.prompt.clarify_already_answered"),
                unauth_msg=_unauthorized(),
                refusal=lambda uid: clarify_refusal(self.clarify_id, uid, extra=self.answer_extra))

        async def _finish(self, interaction: discord.Interaction, color, footer: str, *, log_edit_failure: bool) -> None:
            """Disable the buttons and stamp the embed; fall back to a bare defer."""
            self.resolved = True
            self._disable_all()
            embed = self._first_embed(interaction.message) if interaction.message else None
            if embed:
                embed.color = color
                embed.set_footer(text=footer)
            try:
                await interaction.response.edit_message(embed=embed, view=self)
            except Exception:
                if log_edit_failure:
                    logger.debug("Discord clarify edit_message failed for %s", self.clarify_id, exc_info=True)
                try:
                    await interaction.response.defer()
                except Exception:
                    pass
            finally:
                self.stop()  # answered (or handed to typed text): release the view and its timeout

        async def _resolve_choice(self, interaction: discord.Interaction, index: int, choice: str) -> None:
            """Resolve the clarify with a chosen option."""
            if not await self._admit(interaction):
                return
            display_name = getattr(getattr(interaction, "user", None), "display_name", "user")
            await self._finish(
                interaction, discord.Color.green(),
                _t_discord("platform.discord.prompt.answered_by", _FOOTER_LIMIT, user=display_name, choice=choice),
                log_edit_failure=True)
            # Round-trip the canonical choice text from the entry, not the button label.
            entry = get_pending(self.clarify_id)
            known = entry is not None and entry.choices and 0 <= index < len(entry.choices)
            resolved_text = entry.choices[index] if known else choice
            resolved = resolve_gateway_clarify(self.clarify_id, resolved_text)
            logger.info(
                "Discord clarify button resolved (id=%s, choice_index=%d, user=%s, ok=%s)",
                self.clarify_id, index, getattr(getattr(interaction, "user", None), "id", "?"), resolved,
            )
            logger.debug("Discord clarify choice text (id=%s): %.100r", self.clarify_id, resolved_text)

        def build_modal(self, user_id: str):
            view = self

            class ClarifyAnswerModal(discord.ui.Modal):
                def __init__(self):
                    super().__init__(title=_t_discord("platform.discord.prompt.clarify_title", _MODAL_TITLE_LIMIT),
                                     timeout=view.timeout, custom_id=f"clarify:{view.clarify_id}:modal:{user_id}")
                    self.answer = discord.ui.TextInput(style=discord.TextStyle.paragraph)
                    entry = get_pending(view.clarify_id)
                    question = str(entry.question) if entry else ""
                    self.add_item(discord.ui.Label(
                        text=_t_discord("platform.shared.clarify.answer_title", _MODAL_LABEL_LIMIT),
                        description=_prefix_within_utf16_limit(question, _MODAL_DESCRIPTION_LIMIT) or None,
                        component=self.answer))

                async def on_submit(self, interaction):
                    await view.submit_answer(interaction, str(self.answer.value or ""))

            return ClarifyAnswerModal()

        async def submit_answer(self, interaction: discord.Interaction, answer: str) -> None:
            if not await self._admit(interaction):
                return
            answer = answer.strip()
            if not answer:
                await interaction.response.send_message(
                    _t_discord("platform.shared.clarify.empty_answer", 2000), ephemeral=True)
                return
            await self._settle(
                interaction, SKIPPED if answer.casefold() == "skip" else answer,
                _t_discord(
                    "platform.discord.prompt.answered_by", _FOOTER_LIMIT,
                    user=getattr(interaction.user, "display_name", "user"), choice=answer))

        async def _on_skip(self, interaction: discord.Interaction) -> None:
            if not await self._admit(interaction):
                return
            await self._settle(interaction, SKIPPED, _t_discord(
                "platform.shared.clarify.skipped", _FOOTER_LIMIT,
                user=getattr(interaction.user, "display_name", "user")))

        async def _settle(self, interaction: discord.Interaction, response: str, footer: str) -> None:
            if resolve_gateway_clarify(self.clarify_id, response):
                color = discord.Color.green()
            else:
                color = discord.Color.greyple()
                footer = _t_discord("platform.discord.prompt.expired_footer", _FOOTER_LIMIT)
            logger.info("Discord clarify settled (id=%s, user=%s)",
                        self.clarify_id, getattr(interaction.user, "id", "?"))
            await self._finish(interaction, color, footer, log_edit_failure=True)

        async def _on_other(self, interaction: discord.Interaction) -> None:
            if not await self._admit(interaction):
                return
            try:
                await interaction.response.send_modal(self.build_modal(getattr(interaction.user, "id", "")))
                return
            except Exception:
                logger.warning("Discord clarify modal not shown (id=%s)", self.clarify_id, exc_info=True)
            # Don't pop: the gateway text-intercept needs the entry until the user types.
            mark_awaiting_text(self.clarify_id, literal=True)
            self.awaiting_typed = True
            display_name = getattr(getattr(interaction, "user", None), "display_name", "user")
            await self._finish(
                interaction, discord.Color.blue(),
                t("platform.discord.prompt.awaiting_typed", user=display_name), log_edit_failure=False)

    return ClarifyChoiceView


def _flatten_choice(choice: Any) -> str:
    if choice is None:
        return ""
    if isinstance(choice, str):
        return choice.strip()
    if isinstance(choice, dict):
        # 'name'/'value' excluded: Discord-component-shaped fields would leak raw enum values.
        for key in ("label", "description", "text", "title"):
            value = choice.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
        return ""
    if isinstance(choice, (list, tuple)):
        return " ".join(_flatten_choice(item) for item in choice).strip()
    return str(choice).strip()


class DiscordClarifyMixin:
    renders_clarify_buttons = True
    renders_clarify_skip = True
    _CLARIFY_VIEW_MAX = 1000

    _allowed_user_ids: set
    _allowed_role_ids: set
    _clarify_views: dict
    _send_prompt: Any
    _self_contained_prompt_content: Any

    async def send_clarify(
        self, chat_id: str, question: str, choices: Optional[list], clarify_id: str,
        session_key: str, metadata: Optional[dict[str, Any]] = None,
    ) -> SendResult:
        """Dict choices (LLMs emit ``[{"description": ...}]``) are unwrapped via
        ``label``/``description``/``text``/``title``."""
        from plugins.platforms.discord.adapter import (
            _DISCORD_EMBED_TITLE_LIMIT, ClarifyChoiceView, _truncate_discord_component_text, discord, t)
        view = None

        def _build(_channel):
            nonlocal view
            # Header-only card: the question and hint live
            # in content only, so embed-rendering clients don't see them twice (#114693).
            clarify_title = t("platform.discord.prompt.clarify_title")
            embed = discord.Embed(
                title=_truncate_discord_component_text(f"❓ {clarify_title}", _DISCORD_EMBED_TITLE_LIMIT), color=discord.Color.orange())
            # 5 buttons × 5 rows = 25; two slots are reserved for "Other" and "Skip".
            clean_choices = [s for s in (_flatten_choice(c) for c in (choices or [])) if s][:_CHOICES_MAX]
            if clean_choices:
                hint = t("platform.discord.prompt.clarify_hint_buttons")
                # Button labels clip past ~40 columns on mobile with no tooltip (#78115): when
                # any option is that long, the numbered full text goes in the content too.
                # Capped at half the 2000-char content so the question keeps the rest; every
                # option keeps its line (shortened) so each button still has one to match.
                numbered = numbered_clarify_choices(clean_choices, max_label_cols=40, max_chars=1000,
                                                    escape=lambda s: re.sub(r"([\\*_~`|<>\[\]])", r"\\\1", s))
                if numbered:
                    hint = f"{numbered}\n\n{hint}"
            else:
                hint = t("platform.discord.prompt.clarify_hint_text")
            view = ClarifyChoiceView(
                choices=clean_choices, clarify_id=clarify_id,
                allowed_user_ids=self._allowed_user_ids,
                allowed_role_ids=self._allowed_role_ids,
            )
            content = self._self_contained_prompt_content(
                f"❓ **{clarify_title}**", str(question or "").strip(), tail=f"\n\n{hint}",
            )
            return {"content": content, "embed": embed, "view": view}, view
        result = await self._send_prompt(chat_id, metadata, _build, fail_log="send_clarify")
        if result.success:
            bounded_put(self._clarify_views, clarify_id, view, self._CLARIFY_VIEW_MAX)
        return result

    async def retire_clarify_card(self, clarify_id: str, notice: str) -> None:
        from plugins.platforms.discord.adapter import _truncate_discord_component_text
        view = self._clarify_views.pop(clarify_id, None)
        if view is None or (view.resolved and not view.awaiting_typed):
            return
        view.resolved = True
        view._disable_all()
        view.stop()
        await view._expire_embed(_truncate_discord_component_text(notice, _FOOTER_LIMIT))
