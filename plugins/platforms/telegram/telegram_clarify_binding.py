"""Bind a Telegram clarify prompt to the message that carries its buttons.

A ``cl:<id>:<idx>`` callback is accepted only from the exact ``(chat_id, message_id)`` the clarify was
rendered on. Chat-level authorization proves the caller may answer *some* prompt in that chat; it
cannot tell a deliberate tap on this prompt from a callback that arrived on another message (#102957).
A mismatch leaves the entry pending so the real prompt stays answerable, and is logged with enough
non-secret provenance (callback-query id, caller id, both message identities) to audit afterwards.
"""

from __future__ import annotations

import contextlib
import dataclasses
import html
import logging
from typing import Any, Optional

from gateway.platforms.base import SendResult, utf16_len
from plugins.platforms.telegram.callback_answer import answer_callback
from plugins.platforms.telegram.telegram_clarify_multi import answer_rows, multi_prompt_extras
from plugins.platforms.telegram.telegram_ids import normalize_telegram_chat_id
from approval.clarify_gateway import SKIPPED, resolve_gateway_clarify

logger = logging.getLogger(__name__)

_MESSAGE_LIMIT = 4096


def _ident(value: Any) -> Optional[str]:
    """Normalize a Telegram id (int on the wire, str in state) for comparison."""
    return None if value is None else str(value)


@dataclasses.dataclass(frozen=True)
class ClarifyPrompt:
    """A pending clarify's session key plus the identity of the message that rendered its buttons.
    ``thread_id`` is for the audit line only: the message implies it, and Telegram omits it for a
    forum's General topic, so gating on it would only add false rejects."""

    session_key: str
    chat_id: Optional[str] = None
    message_id: Optional[str] = None
    thread_id: Optional[str] = None
    html_text: str = dataclasses.field(default="", compare=False)

    @classmethod
    def from_sent(cls, session_key: str, msg: Any, html_text: str = "") -> ClarifyPrompt:
        return cls(session_key, _ident(getattr(msg, "chat_id", None)), _ident(getattr(msg, "message_id", None)),
                   _ident(getattr(msg, "message_thread_id", None)), html_text)


class TelegramClarifyCardMixin:
    renders_clarify_buttons = True
    renders_clarify_skip = True

    _bot: Any
    _clarify_state: dict
    _clarify_multi: dict
    _send_prompt: Any
    _metadata_thread_id: Any
    _notify_clarify_expired: Any

    async def send_clarify(
        self, chat_id: str, question: str, choices: Optional[list], clarify_id: str, session_key: str,
        metadata: Optional[dict[str, Any]] = None) -> SendResult:
        """Render a clarify prompt: numbered buttons per choice, then "✏️ Other (type answer)" (flips to
        text-capture mode) and Skip; without choices the next typed message also answers it."""
        from plugins.platforms.telegram.adapter import InlineKeyboardButton, InlineKeyboardMarkup, ParseMode

        def build():
            text = f"❓ {html.escape(question)}"
            keyboard = None
            if choices:
                # Full option text in the body (mobile truncates button labels); buttons keep numeric labels.
                text += "\n\n" + "\n".join(f"{i + 1}. {html.escape(str(c))}" for i, c in enumerate(choices))
                if multi := multi_prompt_extras(self, clarify_id, len(choices)):  # toggles + Send (#154195)
                    text, keyboard = text + multi[0], multi[1]
            if keyboard is None:
                # Telegram caps callback_data at 64 bytes; keep "cl:<id>:<idx>" short.
                rows = [[InlineKeyboardButton(str(idx + 1), callback_data=f"cl:{clarify_id}:{idx}")]
                        for idx in range(len(choices or []))]
                keyboard = InlineKeyboardMarkup(rows + answer_rows(clarify_id))
            return text, keyboard, lambda msg: self._clarify_state.__setitem__(
                clarify_id, ClarifyPrompt.from_sent(session_key, msg, text))

        return await self._send_prompt(
            "send_clarify", chat_id, metadata, build, parse_mode=ParseMode.HTML,
            thread_id=self._metadata_thread_id(metadata))

    async def handle_clarify_skip(
        self, query: Any, clarify_id: str, token: str, prompt: ClarifyPrompt, user_display: str) -> bool:
        if token != "skip":
            return False
        from plugins.platforms.telegram.adapter import _toast, t

        self._clarify_state.pop(clarify_id, None)
        self._clarify_multi.pop(clarify_id, None)
        if not resolve_gateway_clarify(clarify_id, SKIPPED):
            await self._notify_clarify_expired(query, user_display)
            return True
        log_resolved(query, clarify_id, prompt, token, user_display)
        await answer_callback(query, _toast("platform.shared.clarify.skipped", user=user_display))
        await self._close_clarify_card(clarify_id, prompt, t("platform.shared.clarify.skipped", user=user_display))
        return True

    async def retire_clarify_card(self, clarify_id: str, notice: str) -> None:
        prompt = self._clarify_state.pop(clarify_id, None)
        self._clarify_multi.pop(clarify_id, None)
        if prompt is not None:
            await self._close_clarify_card(clarify_id, prompt, notice)

    async def _close_clarify_card(self, clarify_id: str, prompt: ClarifyPrompt, notice: str) -> None:
        if prompt.message_id is None or not self._bot:
            return
        from plugins.platforms.telegram.adapter import ParseMode, _redact_telegram_error_text

        text = f"{prompt.html_text}\n\n<i>{html.escape(notice)}</i>"
        try:
            target = {"chat_id": normalize_telegram_chat_id(prompt.chat_id), "message_id": int(prompt.message_id)}
            if prompt.html_text and utf16_len(text) <= _MESSAGE_LIMIT:
                await self._bot.edit_message_text(text=text, parse_mode=ParseMode.HTML, reply_markup=None, **target)
            else:
                await self._bot.edit_message_reply_markup(reply_markup=None, **target)
        except Exception as exc:  # health: allow BLE001 -- the card is cosmetic; the clarify already ended
            logger.warning("Telegram clarify card retire failed (id=%s): %s", clarify_id,
                           _redact_telegram_error_text(exc))


async def tap_matches_prompt(query: Any, clarify_id: str, prompt: ClarifyPrompt, denial: str) -> bool:
    """True when the tap came from the prompt's own message; otherwise answer ``denial`` and fail closed."""
    if prompt.message_id is None:
        # Only a Bot API send result can leave no message id (no caller input reaches this): resolve
        # rather than strand the prompt.
        logger.warning("Telegram clarify callback unverifiable: no prompt message bound (id=%s)", clarify_id)
        return True
    message = getattr(query, "message", None)
    got_chat, got_msg = _ident(getattr(message, "chat_id", None)), _ident(getattr(message, "message_id", None))
    if (got_chat, got_msg) == (prompt.chat_id, prompt.message_id):
        return True
    logger.warning(
        "Telegram clarify callback rejected: prompt binding mismatch (id=%s, expected chat=%s message=%s thread=%s, "
        "got chat=%s message=%s thread=%s, callback_query=%s, caller_id=%s)", clarify_id, prompt.chat_id,
        prompt.message_id, prompt.thread_id, got_chat, got_msg, _ident(getattr(message, "message_thread_id", None)),
        getattr(query, "id", None), _ident(getattr(getattr(query, "from_user", None), "id", None)))
    with contextlib.suppress(Exception):
        await query.answer(text=denial)
    return False


def log_resolved(query: Any, clarify_id: str, prompt: ClarifyPrompt, choice: str, user_display: str) -> None:
    """Audit line for a resolved clarify: which caller, which callback query, which prompt message."""
    logger.info(
        "Telegram clarify button resolved (id=%s, choice_len=%d, caller_id=%s, callback_query=%s, chat=%s, message=%s)",
        clarify_id, len(choice), _ident(getattr(getattr(query, "from_user", None), "id", None)),
        getattr(query, "id", None), prompt.chat_id, prompt.message_id)
    logger.debug("Telegram clarify choice text (id=%s, user=%s): %.100r", clarify_id, user_display, choice)
