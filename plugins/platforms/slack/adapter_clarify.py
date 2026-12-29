from __future__ import annotations

import html
import logging
import re
from typing import Any, Optional

from gateway.approval_actor import clarify_refusal, refusal_text
from gateway.platforms.base import SendResult
from gateway.platforms.helpers import authorization_ready, clarify_text_with_choices
from approval.clarify_gateway import SKIPPED, get_pending, mark_awaiting_text, resolve_gateway_clarify
from tools.clarify_tool import strip_recommended

try:
    from .adapter_slash_reply import private_channel_asker
except ImportError:  # pragma: no cover - plugin loaded outside package context
    from adapter_slash_reply import private_channel_asker  # type: ignore

logger = logging.getLogger("plugins.platforms.slack.adapter")

_CHOICE_ACTION_PREFIX = "hermes_clarify_choice_"
_SELECT_ACTION = "hermes_clarify_select"
_OTHER_ACTION = "hermes_clarify_other"
_SKIP_ACTION = "hermes_clarify_skip"
_VIEW_CALLBACK = "hermes_clarify_submit"
_BLOCK_ID = "hermes_clarify_block"
_INPUT_ACTION = "hermes_clarify_answer"
_TEXT_LIMIT = 3000
_BUTTONS_MAX = 5
_BLOCKS_MAX = 50
_SELECT_OPTIONS_MAX = 100
_LABEL_LIMIT = 75
_PLACEHOLDER_LIMIT = 150
_MODAL_TITLE_LIMIT = 24
_INPUT_LABEL_LIMIT = 2000
_SLACK_USER_ID = re.compile(r"[UW][A-Z0-9]{2,}")
_CHANNEL_PREFIXES = ("C", "G")


def t(key: str, **kwargs: Any) -> str:
    from plugins.platforms.slack.adapter import t as facade_t
    return facade_t(key, **kwargs)


def _clip_escaped(escaped: str, limit: int = _TEXT_LIMIT) -> str:
    if len(escaped) <= limit:
        return escaped
    return re.sub(r"&[a-z]*$", "", escaped[: limit - 1]) + "…"


def _mrkdwn(text: str, limit: int = _TEXT_LIMIT) -> str:
    return _clip_escaped(html.escape(text, quote=False), limit)


def _split_escaped(escaped: str, count: int) -> list[str]:
    chunks = []
    while len(escaped) > _TEXT_LIMIT and len(chunks) < count - 1:
        cut = max(escaped.rfind(mark, 0, _TEXT_LIMIT) for mark in ("\n", " ")) + 1
        if cut <= _TEXT_LIMIT // 2:
            entity = escaped.rfind("&", _TEXT_LIMIT - len("&amp;") + 1, _TEXT_LIMIT)
            cut = entity if entity >= 0 and escaped.find(";", entity) >= _TEXT_LIMIT else _TEXT_LIMIT
        chunks.append(escaped[:cut])
        escaped = escaped[cut:]
    return [chunk for chunk in [*chunks, _clip_escaped(escaped)] if chunk.strip()]


def _card_text(blocks: list) -> str:
    return _clip_escaped("".join(
        (block.get("text") or {}).get("text", "") for block in blocks if block.get("type") == "section"))


def _resolved_notice(user_name: str, answer: str) -> str:
    room = _TEXT_LIMIT - len(t("platform.slack.clarify.resolved", user=user_name, choice=""))
    return t("platform.slack.clarify.resolved", user=user_name, choice=_mrkdwn(answer, room))


def _plain(text: str, limit: int) -> dict:
    return {"type": "plain_text", "text": text[:limit]}


def _tap_answer(clarify_id: str, token: str, user_name: str) -> Optional[tuple[str, str]]:
    if token == "skip":
        return SKIPPED, t("platform.shared.clarify.skipped", user=user_name)
    try:
        idx = int(token)
    except ValueError:
        return None
    entry = get_pending(clarify_id)
    if entry and entry.choices and 0 <= idx < len(entry.choices):
        choice = str(entry.choices[idx])
        return choice, _resolved_notice(user_name, choice)
    # model-facing fallback; stays English
    return f"choice {idx + 1}", _resolved_notice(user_name, t("platform.slack.clarify.choice_n", n=str(idx + 1)))


def _answer_modal(clarify_id: str, question: str) -> dict:
    title = t("platform.shared.clarify.answer_title")
    return {
        "type": "modal", "callback_id": _VIEW_CALLBACK, "private_metadata": clarify_id,
        "title": _plain(title, _MODAL_TITLE_LIMIT),
        "submit": _plain(t("platform.shared.clarify.submit"), _MODAL_TITLE_LIMIT),
        "blocks": [{
            "type": "input", "block_id": _BLOCK_ID, "label": _plain(question or title, _INPUT_LABEL_LIMIT),
            "element": {"type": "plain_text_input", "action_id": _INPUT_ACTION, "multiline": True},
        }],
    }


class SlackClarifyMixin:
    renders_clarify_buttons = True
    renders_clarify_skip = True

    config: Any
    _clarify_resolved: dict
    _clarify_messages: dict

    def _register_clarify_handlers(self, app) -> None:
        # Block Kit requires unique action IDs within an actions block, hence the indexed buttons.
        app.action(re.compile(rf"^{_CHOICE_ACTION_PREFIX}\d+$"))(self._handle_clarify_action)
        app.action(_SELECT_ACTION)(self._handle_clarify_action)
        app.action(_OTHER_ACTION)(self._handle_clarify_action)
        app.action(_SKIP_ACTION)(self._handle_clarify_action)
        app.view(_VIEW_CALLBACK)(self._handle_clarify_submit)

    def _clarify_choice_elements(self, clarify_id: str, choices: list, numbered: bool) -> list:
        labels = [str(choice).strip() or t("platform.slack.clarify.option_n", n=str(idx + 1))
                  for idx, choice in enumerate(choices)]
        if len(choices) > _BUTTONS_MAX:
            options = [{"text": _plain(f"{idx + 1}. {label}", _LABEL_LIMIT), "value": f"{clarify_id}|{idx}"}
                       for idx, label in enumerate(labels[:_SELECT_OPTIONS_MAX])]
            return [{"type": "static_select", "action_id": _SELECT_ACTION, "options": options,
                     "placeholder": _plain(t("platform.slack.clarify.select_placeholder"), _PLACEHOLDER_LIMIT)}]
        return [
            self._button(
                str(idx + 1) if numbered else label[:_LABEL_LIMIT], f"{_CHOICE_ACTION_PREFIX}{idx}",
                f"{clarify_id}|{idx}", emoji=True,
                style="primary" if idx == 0 and strip_recommended(label) != label else "")
            for idx, label in enumerate(labels)]

    def _requester_tag(self, clarify_id: str, chat_id: str, metadata: Optional[dict[str, Any]]) -> str:
        """``<@id> `` for the member whose message started the turn, in a channel or thread only and only when
        they may answer there; empty when nobody can be named. The id comes from the entry's recorded authority,
        never from the question text, so a model-written mention cannot ping anyone."""
        entry = get_pending(clarify_id)
        authority = getattr(entry, "authority", None) or {}
        requester = str(authority.get("requester_id") or "")
        if (not _SLACK_USER_ID.fullmatch(requester) or authority.get("chat_type") == "dm"
                or not str(chat_id).startswith(_CHANNEL_PREFIXES)):
            return ""
        admitted = self._is_interactive_user_authorized(
            requester, channel_id=chat_id, team_id=self._metadata_team_id(metadata))
        return f"<@{requester}> " if admitted else ""

    async def send_clarify(
        self, chat_id: str, question: str, choices: Optional[list], clarify_id: str,
        session_key: str, metadata: Optional[dict[str, Any]] = None) -> SendResult:
        choices = list(choices or [])
        asker = private_channel_asker(chat_id)
        if asker is not None and asker.get("late"):  # its answers go to the direct message: buttons too
            chat_id, metadata = (await self._file_target(chat_id, None))[0], {"slack_team_id": asker["team_id"]}
        elif asker is not None:  # buttons would show it to the channel
            return await super().send_clarify(
                chat_id=chat_id, question=question, choices=choices, clarify_id=clarify_id,
                session_key=session_key, metadata=metadata)
        head = f"{self._requester_tag(clarify_id, chat_id, metadata)}❓ {html.escape(question or '', quote=False)}"
        if choices:
            # Slack clips button labels with no tooltip (#78115), so long options are listed in the body.
            body, numbered = clarify_text_with_choices(
                head, choices, limit=_TEXT_LIMIT, escape=lambda text: html.escape(text, quote=False),
                max_label_cols=_LABEL_LIMIT - len(f"{len(choices)}. ") if len(choices) > _BUTTONS_MAX else 48)
            sections = [body]
        else:
            numbered, sections = False, _split_escaped(head, _BLOCKS_MAX - 1)

        def _build() -> tuple[str, list]:
            elements = self._clarify_choice_elements(clarify_id, choices, numbered)
            elements += [
                self._button(t(key)[:_LABEL_LIMIT], action_id, f"{clarify_id}|{token}", emoji=True)
                for key, action_id, token in (
                    ("platform.slack.clarify.other", _OTHER_ACTION, "other"),
                    ("platform.shared.clarify.skip", _SKIP_ACTION, "skip"))]
            blocks = [{"type": "section", "text": {"type": "mrkdwn", "text": text}} for text in sections]
            blocks += [{"type": "actions", "elements": elements[start:start + _BUTTONS_MAX]}
                       for start in range(0, len(elements), _BUTTONS_MAX)]
            return sections[0], blocks

        # Bare-ts key (not workspace-scoped) so the action handler's atomic-pop guard
        # can reject double-clicks (mirrors _clarify_resolved).
        result = await self._send_interactive_prompt(
            chat_id, metadata, _build, "send_clarify",
            resolved=self._clarify_resolved, resolved_max=self._CLARIFY_RESOLVED_MAX,
            team_scoped_key=False, sanitize=False)
        if result.success and result.message_id:
            response_channel = str((result.raw_response or {}).get("channel") or chat_id)
            card_text = _clip_escaped("".join(sections))
            self._clarify_messages[clarify_id] = (response_channel, result.message_id, card_text)
            self._trim_oldest_dict_entries(self._clarify_messages, self._CLARIFY_MESSAGE_MAX)
        return result

    async def _update_clarify_message(
        self, channel_id: str, msg_ts: str, question_text: str, decision_text: str) -> None:
        """Rewrite a clarify message to show the outcome and drop the buttons."""
        await self._finalize_interactive_message(
            channel_id, msg_ts, question_text, decision_text, "Clarification", "clarify", sanitize=False
        )

    async def retire_clarify_card(self, clarify_id: str, notice: str) -> None:
        """Rewrite a still-live clarify card into a terminal, button-less state.

        The gateway calls this whenever it ends a clarify without a button click — the wait
        timed out, the session was reset, or unmatched free prose superseded the prompt — so
        the card stops advertising an answer path the released clarify can no longer accept.
        Keyed by clarify_id, so a late call cannot touch a newer prompt; no-op once resolved.
        """
        target = self._clarify_messages.pop(clarify_id, None)
        if target is None:
            return
        channel_id, msg_ts, question_text = target
        # A late action handler must be a no-op while the best-effort chat.update is in flight.
        self._clarify_resolved[msg_ts] = True
        await self._update_clarify_message(channel_id, msg_ts, question_text, _mrkdwn(notice))

    async def _handle_clarify_action(self, ack, body, action) -> None:
        """Handle a clarify click (a choice, "Other" or "Skip") from Block Kit."""
        await ack()
        action_id, value, message, msg_ts, channel_id, user_name, user_id = self._interaction_fields(body, action)
        value = value or (action.get("selected_option") or {}).get("value", "")
        if "|" not in value:  # value packs ``clarify_id|<idx|other|skip>``
            logger.warning("[Slack] Malformed clarify value: %s", value)
            return
        clarify_id, token = value.split("|", 1)
        await authorization_ready(self)
        admitted = self._is_interactive_user_authorized(user_id, channel_id=channel_id, user_name=user_name)
        if not admitted:
            logger.warning("[Slack] Unauthorized clarify click by %s", user_id)
        refusal = clarify_refusal(clarify_id, user_id, extra=self.config.extra, admitted=admitted)
        if await self._refuse_other_requester(refusal, body) or not admitted:
            return
        expired_text = t("platform.slack.clarify.expired", user=user_name)
        if action_id == _OTHER_ACTION or token == "other":
            if self._clarify_resolved.get(msg_ts, True) or await self._open_clarify_modal(clarify_id, body):
                return
            if self._clarify_resolved.pop(msg_ts, True):
                return
            original_text = _card_text(message.get("blocks", []))
            if not mark_awaiting_text(clarify_id, literal=True):
                # Entry evicted/gateway restarted — a typed answer would go nowhere.
                self._clarify_messages.pop(clarify_id, None)
                await self._update_clarify_message(channel_id, msg_ts, original_text, expired_text)
                return
            # Not terminal: the clarify stays pending for typed text, so keep the card entry —
            # the gateway still has to retire it on timeout / reset / typed answer.
            await self._update_clarify_message(
                channel_id, msg_ts, original_text, t("platform.slack.clarify.awaiting", user=user_name))
            return
        answer = _tap_answer(clarify_id, token, user_name)
        if answer is None:
            logger.warning("[Slack] Invalid clarify choice token: %s", token)
            return
        # Double-click guard — atomic pop (mirrors approval).
        if self._clarify_resolved.pop(msg_ts, True):
            return
        # A choice or skip click is terminal either way (resolved or expired): the card no longer needs retiring.
        self._clarify_messages.pop(clarify_id, None)
        original_text = _card_text(message.get("blocks", []))
        resolved_text, notice = answer
        entry = get_pending(clarify_id)
        if resolve_gateway_clarify(clarify_id, resolved_text):
            if entry is not None and entry.quiet_receipt:
                notice = "⏭️" if resolved_text == SKIPPED else "✅"
            await self._update_clarify_message(channel_id, msg_ts, original_text, notice)
            # Privacy: choice text may carry user context — INFO gets metadata only.
            logger.info(
                "Slack button resolved clarify (id=%s, choice=%s, user=%s)", clarify_id, token, user_id)
            logger.debug("Slack clarify choice text (id=%s): %.100r", clarify_id, resolved_text)
        else:
            # Entry evicted/gateway restarted — show expiry, not a misleading ✓.
            await self._update_clarify_message(channel_id, msg_ts, original_text, expired_text)
            logger.warning(
                "[Slack] clarify resolve returned False (id=%s) — expired/reset", clarify_id)

    async def _open_clarify_modal(self, clarify_id: str, body: dict) -> bool:
        entry = get_pending(clarify_id)
        trigger_id = str(body.get("trigger_id") or "")
        if entry is None or not trigger_id:
            return False
        channel_id = (body.get("channel") or {}).get("id", "")
        team_id = self._event_team_id({}, body, install_set=getattr(self, "_team_clients", None))
        try:
            await self._get_client(channel_id, team_id=team_id or None).views_open(
                trigger_id=trigger_id, view=_answer_modal(clarify_id, entry.question))
        except Exception:
            logger.warning("[Slack] Could not open the clarify modal", exc_info=True)
            return False
        return True

    async def _handle_clarify_submit(self, ack, body, view) -> None:
        clarify_id = str((view or {}).get("private_metadata") or "")
        values = ((view or {}).get("state") or {}).get("values") or {}
        answer = str(((values.get(_BLOCK_ID) or {}).get(_INPUT_ACTION) or {}).get("value") or "").strip()

        async def _reject(message: str) -> None:
            await ack(response_action="errors", errors={_BLOCK_ID: message})

        card = self._clarify_messages.get(clarify_id)
        if card is None:
            await _reject(t("gateway.clarify.expired"))
            return
        channel_id, msg_ts, question_text = card
        user = (body or {}).get("user") or {}
        user_id, user_name = str(user.get("id") or ""), user.get("name") or user.get("username") or "unknown"
        await authorization_ready(self)
        admitted = self._is_interactive_user_authorized(user_id, channel_id=channel_id, user_name=user_name)
        if refusal := clarify_refusal(clarify_id, user_id, extra=self.config.extra, admitted=admitted):
            await _reject(refusal_text(refusal))
            return
        if not admitted:
            logger.warning("[Slack] Unauthorized clarify submit by %s", user_id)
            await ack()
            return
        if not answer:
            await _reject(t("platform.shared.clarify.empty_answer"))
            return
        entry = get_pending(clarify_id)
        skipped = answer.casefold() == "skip"
        resolved = resolve_gateway_clarify(clarify_id, SKIPPED if skipped else answer)
        self._clarify_messages.pop(clarify_id, None)
        self._clarify_resolved.pop(msg_ts, None)
        if not resolved:
            await _reject(t("gateway.clarify.expired"))
            await self._update_clarify_message(
                channel_id, msg_ts, question_text, t("platform.slack.clarify.expired", user=user_name))
            return
        await ack()
        if entry is not None and entry.quiet_receipt:
            notice = "⏭️" if skipped else "✅"
        else:
            notice = _resolved_notice(user_name, answer)
        await self._update_clarify_message(channel_id, msg_ts, question_text, notice)
        logger.info("Slack modal resolved clarify (id=%s, user=%s)", clarify_id, user_id)
