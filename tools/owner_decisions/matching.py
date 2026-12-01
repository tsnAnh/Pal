from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence

from tools.owner_decisions.model import Decision, Scope

MAX_TOPIC_WORDS = 4
_MIN_SHARED_TEXT_WORDS = 2
_MODEL_TOPIC_SOURCE = "message:"
PROFILE_SOURCE = "profile:"
_WORD = re.compile(r"[^\W_]+")
_STOPWORDS = frozenset("""
a about an and any are as at be build but by can choose could did do does for from get go has have how i if in into
is it its like may me might must my need next no not now of on one or our pick please shall should so start than that
the their them then there these they this those to us use used using want was we what when where which who whom whose
why will with would yes you your
bạn cho có của dùng được gì hay không là làm mình muốn nào nên sẽ thì tôi và với
""".split())
_ACTION_VERBS = frozenset("""
allow approve archive authorize buy cancel charge confirm delete deploy disable drop erase execute grant invite kill
merge overwrite pay post proceed publish purchase push refund release remove reset restart revoke rotate run send ship
spend submit terminate transfer uninstall wipe
""".split())
_ACTION_FORMS = frozenset("paid sent spent bought ran duyệt gửi huỷ hủy mua trả xoá xóa đăng".split())
_ACTION_PHRASES = ("go ahead", "do you want me to", "want me to", "cho phép")
_ASKS_LEAVE = re.compile(r"^\W*(?:(?:can|could|may|shall|should)\s+i|(?:may|shall)\s+we|ready\s+to|ok(?:ay)?\s+to"
                         r"|is\s+it\s+ok(?:ay)?)\b")


def _inflections(verb: str) -> set[str]:
    stem = verb.removesuffix("e")
    doubled = stem + stem[-1]
    return {verb, f"{verb}s", f"{verb}es", f"{stem}ed", f"{stem}ing", f"{doubled}ed", f"{doubled}ing"}


_ACTION_WORDS = _ACTION_FORMS.union(*map(_inflections, _ACTION_VERBS))


def _fold(text: str) -> str:
    return unicodedata.normalize("NFC", str(text or "")).casefold()


def _singular(word: str) -> str:
    return word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word


def content_words(text: str) -> list[str]:
    words = (_singular(w) for w in _WORD.findall(_fold(text)) if w not in _STOPWORDS)
    return list(dict.fromkeys(w for w in words if len(w) > 1 or w.isdigit()))


def topic_from(text: str) -> str:
    return " ".join(content_words(text)[:MAX_TOPIC_WORDS])


def topic_key(topic: str) -> frozenset[str]:
    return frozenset(content_words(topic) or _WORD.findall(_fold(topic)))


def names_action(topic: str) -> bool:
    return bool(_ACTION_VERBS.intersection(_WORD.findall(_fold(topic))))


def asks_permission(question: str, choices: Sequence[str] = ()) -> bool:
    folded = _fold(question)
    words = _WORD.findall(" ".join([folded, *map(_fold, choices)]))
    return (bool(_ACTION_WORDS.intersection(words)) or any(p in folded for p in _ACTION_PHRASES)
            or bool(_ASKS_LEAVE.match(folded)) and " or " not in folded)


def settles(decision: Decision, question: str, choices: Sequence[str] = ()) -> bool:
    """A local answer hides a card from the owner, so the question must name the topic and nothing else,
    and a topic the model chose must also appear in the owner's own sentence."""
    asked = set(content_words(question))
    topic = topic_key(decision.topic)
    if not asked or topic != asked or asks_permission(question, choices):
        return False
    return (not decision.source.startswith((_MODEL_TOPIC_SOURCE, PROFILE_SOURCE))
            or topic <= set(content_words(decision.text)))


def relevant(decision: Decision, message: str) -> bool:
    if decision.scope is Scope.GLOBAL:
        return True
    words = set(content_words(message))
    return (bool(topic_key(decision.topic) & words)
            or len(words & set(content_words(decision.text))) >= _MIN_SHARED_TEXT_WORDS)
