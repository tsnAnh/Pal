from __future__ import annotations

import json
import logging
import re
import unicodedata
from collections import Counter
from itertools import islice
from pathlib import Path
from typing import Any, Optional

from agent.turn_author import SYNTHETIC_PLATFORMS
from agent.user_turn_text import typed_user_texts
from tools.approval_card_text import detect_language
from tools.bot_mode_about_you import about_you_root
from tools.bot_dm_language import foreign_script, strip_exempt
from tools.bot_dm_wire import is_reply_wake, split_sender_stamp
from tools.owner_decisions.capture import on_owner_surface
from utils.files import atomic_json_write

logger = logging.getLogger("run_agent")

ENGLISH = "English"
VIETNAMESE = "Vietnamese"
STATE_FILE = "owner-language.json"
NOTE_TEMPLATE = (
    "[System: The person you talk to writes {label}. Everything they read from you this turn is in {that}: "
    "replies, progress lines, questions, options and card text, whatever language tool output, other bots or "
    "system notes use, unless they just asked for another one. Messages to other bots, commits, code and pull "
    "requests stay in English.]"
)

BOT_TURN_NOTE = (
    "[System: Another bot wrote this message and reads this turn. Write every line of it in English: progress lines "
    "and the final reply, terse and factual, with nothing addressed to the person you talk to and none of the tone "
    "you use with them. Only a question card for them is in {that}.]"
)
BOT_REWRITE = (
    "[System: Your last message answers another bot and is not all in English, so it was not sent. Send it again in "
    "English: the same facts and links, terse, nothing addressed to the person you talk to, nothing about this note.]"
)
REWRITE_TEMPLATE = (
    "[System: Your last message is in English, but the person you talk to reads {that}, so it was not sent. Send it "
    "again in {that}: the same facts, links and length, nothing about this note. Only if they asked for that text in "
    "English just now, send it unchanged.]"
)
REWRITE_FLAG = "_reply_language_synthetic"

_NAMED_LANGUAGES = frozenset({VIETNAMESE, "Chinese", "Japanese", "Korean"})
_STORED_LANGUAGE = re.compile(r"[A-Z][a-z]{1,23}(?: script)?")
_WORD = re.compile(r"[^\W\d_]+")
_ENGLISH_MARKERS = frozenset(
    "the and you your this that with for what why how please are is was were not it its of in on at by from "
    "have has will would should could".split())
_MIN_ENGLISH_WORDS = 3
_MIN_ENGLISH_MARKER_SHARE = 0.2
_MIN_VIETNAMESE_WORDS = 2
_TYPED_ROWS_READ = 50
_MESSAGES_WEIGHED = 5
_NOT_THE_PERSONS_WORDS = re.compile(r"^[ \t]*(?:>.*|\[.*\]|@file:.*)$", re.MULTILINE)
_MACHINE_ROW = re.compile(r'\[(?:Scheduled task "|Cronjob "|ASYNC DELEGATION |IMPORTANT: |message_agent outcome |System: )'
                          r"|(?:Blocked by |No progress since ).*Next step ready: ", re.DOTALL)


def spoken_language(text: str) -> Optional[str]:
    from agent.context_compressor import _authored_request_text

    own_words = _NOT_THE_PERSONS_WORDS.sub(" ", _authored_request_text(text))
    residue = unicodedata.normalize("NFC", strip_exempt(own_words))
    words = _WORD.findall(residue)
    if sum(detect_language(word) == "vi" for word in words) >= _MIN_VIETNAMESE_WORDS:
        return VIETNAMESE
    markers = sum(word.lower() in _ENGLISH_MARKERS for word in words)
    if len(words) >= _MIN_ENGLISH_WORDS and markers / len(words) >= _MIN_ENGLISH_MARKER_SHARE:
        return ENGLISH
    if (script := foreign_script(residue)) is not None:
        return script
    return VIETNAMESE if detect_language(residue) == "vi" else None


def _in_words(language: str) -> str:
    return language if language in _NAMED_LANGUAGES else f"a language in {language}"


def render_note(language: str) -> str:
    return NOTE_TEMPLATE.format(label=_in_words(language),
                                that=language if language in _NAMED_LANGUAGES else "that language")


def _by_a_bot(agent: Any) -> bool:
    author = getattr(agent, "_turn_author", None)
    return isinstance(author, dict) and bool(author.get("is_bot"))


def _answers_a_bot(agent: Any) -> bool:
    return _by_a_bot(agent) and not is_reply_wake(agent._turn_author)


def take_rewrite_request(agent: Any, reply: Any) -> Optional[str]:
    """Once per turn: what to tell the model when its reply is in the wrong language for who reads it."""
    language = getattr(agent, "_owner_language", None)
    if not isinstance(language, str) or not isinstance(reply, str):
        return None
    written = spoken_language(reply)
    to_a_bot = _answers_a_bot(agent)
    if written is None or (written == ENGLISH) is to_a_bot:
        return None
    agent._owner_language = None
    return BOT_REWRITE if to_a_bot else REWRITE_TEMPLATE.format(that=_in_words(language))


def _typed_language(rows: list[Any]) -> Optional[str]:
    """The language of most of the person's recent messages (the newest one on a tie), so a short English
    request such as "merge #12 in the app" does not switch a Vietnamese chat."""
    typed = (spoken_language(text) for text in islice(typed_user_texts(rows), _TYPED_ROWS_READ)
             if split_sender_stamp(text) is None and not _MACHINE_ROW.match(text))
    recent = list(islice((language for language in typed if language is not None), _MESSAGES_WEIGHED))
    return Counter(recent).most_common(1)[0][0] if recent else None


def _stored_language(path: Path) -> Optional[str]:
    try:
        language = json.loads(path.read_text(encoding="utf-8-sig")).get("language")
    except (OSError, ValueError, AttributeError):
        return None
    return language if isinstance(language, str) and _STORED_LANGUAGE.fullmatch(language) else None


def _remember(path: Path, language: str) -> None:
    if _stored_language(path) == language:
        return
    try:
        atomic_json_write(path, {"language": language}, mode=0o600)
    except OSError:
        logger.warning("owner language not saved at %s", path, exc_info=True)


def _state_path(agent: Any) -> Path:
    from agent.system_prompt import _agent_home
    from hermes_constants import get_hermes_home

    return about_you_root(_agent_home(agent) or get_hermes_home()) / STATE_FILE


def _typed_this_turn_by_a_machine(agent: Any) -> bool:
    return bool(getattr(agent, "_synthetic_turn", False)) or _by_a_bot(agent)


def _resolve(agent: Any, messages: list[Any], current_turn_user_idx: int) -> Optional[str]:
    path = _state_path(agent)
    owner_surface = on_owner_surface()
    typed = None
    if getattr(agent, "platform", None) not in SYNTHETIC_PLATFORMS:
        earlier = messages[:current_turn_user_idx] if (
            _typed_this_turn_by_a_machine(agent) and 0 <= current_turn_user_idx < len(messages)) else messages
        typed = _typed_language(earlier)
    if typed is not None:
        if owner_surface:
            _remember(path, typed)
        return typed
    return _stored_language(path) if owner_surface else None


def stage_owner_language_note(agent: Any, messages: list[Any], current_turn_user_idx: int) -> bool:
    agent._owner_language = None
    if (getattr(agent, "provider", None) == "moa" or getattr(agent, "api_mode", None) == "codex_app_server"
            or getattr(agent, "_delegate_depth", 0) > 0):
        return False
    language = _resolve(agent, messages, current_turn_user_idx)
    if language in (None, ENGLISH):
        return False
    agent._owner_language = language
    agent._owner_language_note = (BOT_TURN_NOTE.format(that=_in_words(language)) if _answers_a_bot(agent)
                                  else render_note(language))
    return True
