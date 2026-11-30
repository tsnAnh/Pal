from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from enum import Enum

from gateway.proactive_scorecard.patterns import fold, question_text
from tools.clarify_split import OPTION_MAX_CHARS

_TAIL_LINES = 8
_PHRASE_LINES = 3
_SHORT_CHARS = 600
_SHORT_LINES = 8
_MAX_OPTIONS = 10


class Signal(Enum):
    TRAILING_QUESTION = "trailing_question"
    ASK_PHRASE = "ask_phrase"
    OPTION_LIST = "option_list"


@dataclass(frozen=True, slots=True)
class PlainQuestion:
    context: str
    head: str
    options: tuple[str, ...]
    recommended: bool


def compile_patterns(*patterns: str) -> tuple[re.Pattern, ...]:
    return tuple(re.compile(pattern) for pattern in patterns)


def any_match(patterns: tuple[re.Pattern, ...], folded: str) -> bool:
    return any(pattern.search(folded) for pattern in patterns)


ASK_PHRASES = compile_patterns(
    r"\bwhich (one|option|would you|do you)\b",
    r"\b(do|would) you (want|like|prefer)\b",
    r"(?<!neu )\b(ban|anh|chi|sep) (co )?muon\b",
    r"\bchon (cai|phuong an|option) nao\b",
)
NUMBERED_OPTION = re.compile(r"^\s*(\d{1,2}|[A-Da-d])[.)]\s+(?=\S)")
_CHOICE_CUES = compile_patterns(r"\?", r"\b(option|choose|pick|select|reply with|chon|phuong an|lua chon)\b")
_PICK_CUES = compile_patterns(r"\b(which|pick|choose|select|options?|prefer|reply|chon|phuong an)\b")
_READER_CUES = compile_patterns(r"\b(you|your|bạn|ban|anh|chị|chi|sếp|sep)\b", r"\b(should|shall) (i|we)\b")
_STOCK_QUESTIONS = compile_patterns(
    r"\banything else\b",
    r"\bany (other |more |further )?questions\b",
    r"\b(does|did) (that|this) help\b",
    r"\bmakes? sense\W*$",
    r"\bsounds? (good|ok|okay|fine)\W*$",
    r"\bhow (can|may) i (help|assist)\b",
    r"\bwhat can i (do for you|help)\b",
    r"\bhow are you\b",
    r"\bwho knows\b",
    r"\bwho would have\b",
    r"(,\s*|^\W*)(right|okay)\W*$",
    r"\bcon gi( nua| khac)* khong\b",
    r"\bgiup( duoc)? gi( duoc)?( them)? cho (ban|anh|chi|sep|em)\b",
    r"\b(ban|anh|chi|sep) (co )?khoe khong\b",
)
_RECOMMEND_MARKS = frozenset({"recommended", "khuyen dung", "de xuat"})
_ASIDE = re.compile(r"\s*(?:[(\[]([^()\[\]]+)[)\]]|(?:\s[-–]|—)([^()\[\]—–-]+?))[\s.]*$")
_BOLD = re.compile(r"\*\*(.+?)\*\*")
_WRAPPED = re.compile(r"^(__|[*_`])((?:(?!\1).)+)\1$")
_FENCED_BLOCK = re.compile(r"```.*?(?:```|\Z)", re.DOTALL)
_QUOTED_LINE = re.compile(r"^\s*>.*$", re.MULTILINE)
_PARAGRAPH_BREAK = re.compile(r"\n\s*\n")
_SENTENCE_END = re.compile(r"(?<=[.!?…])\s+")


def own_words(text: str) -> str:
    return _QUOTED_LINE.sub("", _FENCED_BLOCK.sub("", text)).strip()


def question_signals(text: str) -> frozenset[Signal]:
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines:
        return frozenset()
    tail = lines[-_TAIL_LINES:]
    folded_tail = fold("\n".join(tail))
    found = set()
    if question_text(lines[-1]) is not None:
        found.add(Signal.TRAILING_QUESTION)
    if any_match(ASK_PHRASES, fold("\n".join(lines[-_PHRASE_LINES:]))):
        found.add(Signal.ASK_PHRASE)
    if sum(1 for line in tail if NUMBERED_OPTION.match(line)) >= 2 and (
            any_match(_CHOICE_CUES, folded_tail) or any_match(ASK_PHRASES, folded_tail)):
        found.add(Signal.OPTION_LIST)
    return frozenset(found)


def parse_plain_question(text: str) -> PlainQuestion | None:
    body = text.strip()
    if not body or "MEDIA:" in body or "[[" in body:
        return None
    spoken = own_words(body)
    if not spoken or spoken.splitlines()[-1].strip() != body.splitlines()[-1].strip():
        return None
    signals = question_signals(body)
    if Signal.OPTION_LIST in signals and (listed := _listed_question(body)):
        return listed
    return _trailing_question(body, spoken) if Signal.TRAILING_QUESTION in signals else None


def _trailing_question(body: str, spoken: str) -> PlainQuestion | None:
    if len(spoken) > _SHORT_CHARS or sum(1 for line in spoken.splitlines() if line.strip()) > _SHORT_LINES:
        return None
    head = _PARAGRAPH_BREAK.split(body)[-1].strip()
    last = head.splitlines()[-1]
    if question_text(last) is None:
        return None
    asked = [sentence for sentence in _SENTENCE_END.split(fold(last)) if "?" in sentence]
    if any_match(_STOCK_QUESTIONS, asked[-1]):
        return None
    return PlainQuestion(body.removesuffix(head).strip(), head, (), False)


def listed_options(question: str) -> PlainQuestion | None:
    body = question.strip()
    lines = body.splitlines()
    found = _item_choices(lines) if own_words(body) == body else None
    if found is None:
        return None
    block, labels, recommended = found
    lead = "\n".join(lines[:block[0]]).strip()
    trailing = [line.strip() for line in lines[block[-1] + 1:] if line.strip()]
    head = "\n".join(part for part in (lead, *trailing) if part)
    asks = question_text(lead.rpartition("\n")[2]) is not None or _tells_to_pick(head)
    return PlainQuestion("", head, labels, recommended) if asks and len(trailing) <= 1 else None


def _listed_question(body: str) -> PlainQuestion | None:
    lines = body.splitlines()
    found = _item_choices(lines)
    if found is None:
        return None
    block, labels, recommended = found
    head = _asking_lines(lines, block)
    if not head:
        return None
    context = "\n".join(lines[:head[0]]).strip()
    return PlainQuestion(context, "\n".join(lines[index].strip() for index in head), labels, recommended)


def _item_choices(lines: list[str]) -> tuple[list[int], tuple[str, ...], bool] | None:
    block = _last_item_block(lines)
    if not 2 <= len(block) <= _MAX_OPTIONS:
        return None
    items = [(NUMBERED_OPTION.match(lines[index]), lines[index]) for index in block]
    if not _sequential([match.group(1) for match, _ in items]):
        return None
    labels, recommended = _choice_labels([line[match.end():].strip() for match, line in items])
    return (block, labels, recommended) if labels else None


def _last_item_block(lines: list[str]) -> list[int]:
    block: list[int] = []
    for index in reversed(range(len(lines))):
        if NUMBERED_OPTION.match(lines[index]):
            block.append(index)
        elif block and lines[index].strip():
            break
    return block[::-1]


def _sequential(markers: list[str]) -> bool:
    first = markers[0]
    if first == "1":
        return markers == [str(number) for number in range(1, len(markers) + 1)]
    return first in ("A", "a") and markers == [chr(ord(first) + offset) for offset in range(len(markers))]


def _asking_lines(lines: list[str], block: list[int]) -> list[int]:
    lead = next((index for index in reversed(range(block[0])) if lines[index].strip()), None)
    after = [index for index in range(block[-1] + 1, len(lines)) if lines[index].strip()]
    lead_questions = lead is not None and question_text(lines[lead]) is not None
    lead_introduces = lead is not None and lines[lead].rstrip(" *_`").endswith(":")
    if not after:
        asks = lead_questions and _asks_the_reader(lines[lead])
        return [lead] if asks or (lead_introduces and _tells_to_pick(lines[lead])) else []
    closing = lines[after[0]]
    if len(after) > 1 or question_text(closing) is None or not _tells_to_pick(closing):
        return []
    return [lead, after[0]] if lead_questions or lead_introduces else after


def _tells_to_pick(line: str) -> bool:
    folded = fold(line)
    return any_match(_PICK_CUES, folded) or any_match(ASK_PHRASES, folded)


def _asks_the_reader(line: str) -> bool:
    return _tells_to_pick(line) or any_match(_READER_CUES, unicodedata.normalize("NFC", line).casefold())


def _choice_labels(items: list[str]) -> tuple[tuple[str, ...], bool]:
    labels = [_unwrap(item) for item in items]
    unmarked = [_without_mark(label) for label in labels]
    marked = [index for index, (label, bare) in enumerate(zip(labels, unmarked)) if bare != label]
    recommended = len(marked) == 1
    if recommended:
        best = marked[0]
        labels = [unmarked[best], *labels[:best], *labels[best + 1:]]
    usable = all(label and len(label) <= OPTION_MAX_CHARS and question_text(label) is None for label in labels)
    if not usable or len({label.casefold() for label in labels}) < len(labels):
        return (), False
    return tuple(labels), recommended


def _unwrap(label: str) -> str:
    label = _BOLD.sub(r"\1", label).strip()
    while wrapped := _WRAPPED.match(label):
        label = wrapped.group(2).strip()
    return label


def _without_mark(label: str) -> str:
    aside = _ASIDE.search(label)
    if aside is None or fold(aside.group(1) or aside.group(2)).strip(" .") not in _RECOMMEND_MARKS:
        return label
    return _unwrap(label[:aside.start()])
