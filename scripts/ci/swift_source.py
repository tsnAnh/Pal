from __future__ import annotations

import re
from bisect import bisect_right
from dataclasses import dataclass
from pathlib import Path

UI_PROTOCOLS = frozenset({
    "View", "ViewModifier", "Commands", "Scene",
    "UIViewRepresentable", "NSViewRepresentable", "UIViewControllerRepresentable", "NSViewControllerRepresentable",
})
KEYWORDS_AFTER_DECL = r"(?!func\b|var\b|let\b|init\b|subscript\b|deinit\b)"
DECL = re.compile(
    r"^[ \t]*((?:(?:@\w+(?:\([^)\n]*\))?|public|private|fileprivate|internal|open|final|indirect|nonisolated)\s+)*)"
    rf"(struct|class|enum|actor|extension|protocol)\s+{KEYWORDS_AFTER_DECL}([A-Za-z_][\w.]*)",
    re.MULTILINE,
)
GENERICS = re.compile(r"<[^<>]*(?:<[^<>]*>[^<>]*)*>")
WORD = re.compile(r"\b\w+\b")


def _string_end(text: str, start: int) -> int:
    quote = '"""' if text.startswith('"""', start) else '"'
    i, n = start + len(quote), len(text)
    while i < n:
        if text.startswith(quote, i):
            return i + len(quote)
        if text.startswith("\\(", i):
            i = _interpolation_end(text, i + 2)
        elif text[i] == "\\":
            i += 2
        elif text[i] == "\n" and quote == '"':
            return i
        else:
            i += 1
    return n


def _interpolation_end(text: str, i: int) -> int:
    depth = 1
    while i < len(text) and depth:
        if text[i] == '"':
            i = _string_end(text, i)
            continue
        depth += (text[i] == "(") - (text[i] == ")")
        i += 1
    return i


def _block_comment_end(text: str, start: int) -> int:
    depth, i = 1, start + 2
    while i < len(text) and depth:
        if text.startswith("/*", i):
            depth, i = depth + 1, i + 2
        elif text.startswith("*/", i):
            depth, i = depth - 1, i + 2
        else:
            i += 1
    return i


def mask(text: str) -> str:
    """Blank comments and string literals, keeping every offset and newline."""
    out = list(text)
    i, n = 0, len(text)
    while i < n:
        if text.startswith("//", i):
            end = text.find("\n", i)
            end = n if end < 0 else end
        elif text.startswith("/*", i):
            end = _block_comment_end(text, i)
        elif text[i] == '"':
            end = _string_end(text, i)
        else:
            i += 1
            continue
        for k in range(i, end):
            if out[k] != "\n":
                out[k] = " "
        i = end
    return "".join(out)


def close_brace(text: str, open_index: int) -> int:
    depth = 0
    for i in range(open_index, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return i
    return len(text) - 1


@dataclass(frozen=True)
class Source:
    rel: str
    raw: str
    text: str
    starts: tuple[int, ...]

    def line(self, offset: int) -> int:
        return bisect_right(self.starts, offset)

    def line_start(self, offset: int) -> int:
        return self.starts[self.line(offset) - 1]


def load(root: Path, path: Path) -> Source:
    raw = path.read_text(encoding="utf-8-sig")
    text = mask(raw)
    starts = (0, *(m.end() for m in re.finditer("\n", text)))
    return Source(path.relative_to(root).as_posix(), raw, text, starts)


@dataclass(frozen=True)
class Decl:
    name: str
    keyword: str
    private: bool
    conforms: frozenset[str]
    start: int
    body: int
    end: int

    @property
    def conforms_ui(self) -> bool:
        return bool(self.conforms & UI_PROTOCOLS)

    def contains(self, offset: int) -> bool:
        return self.start <= offset <= self.end


def _conformances(head: str) -> frozenset[str]:
    head = head.split(" where ")[0]
    while GENERICS.search(head):
        head = GENERICS.sub("", head)
    return frozenset(WORD.findall(head.split(":", 1)[1])) if ":" in head else frozenset()


def decls(src: Source) -> list[Decl]:
    found = []
    for match in DECL.finditer(src.text):
        body = src.text.find("{", match.end())
        head = src.text[match.end():body] if body >= 0 else "}"
        if "}" in head or ";" in head:
            continue
        mods, keyword, name = match.group(1), match.group(2), match.group(3)
        found.append(Decl(
            name, keyword, bool(re.search(r"\b(?:private|fileprivate)\b", mods)), _conformances(head),
            src.line_start(match.start()), body, close_brace(src.text, body),
        ))
    return found


def top_level(found: list[Decl]) -> list[Decl]:
    return [d for d in found if not any(o is not d and o.body < d.start <= o.end for o in found)]


def innermost(found: list[Decl], offset: int) -> Decl | None:
    inside = [d for d in found if d.body < offset <= d.end]
    return min(inside, key=lambda d: d.end - d.body) if inside else None


def function_bodies(src: Source, name: str) -> list[tuple[int, int]]:
    if name == "init":
        pattern = re.compile(r"\binit[?!]?\s*\(")
    else:
        pattern = re.compile(rf"\b(?:func|var)\s+{re.escape(name)}\b")
    spans = []
    for match in pattern.finditer(src.text):
        body = _body_open(src.text, match.end())
        if body >= 0:
            spans.append((body, close_brace(src.text, body)))
    return spans


def _body_open(text: str, start: int) -> int:
    depth = 0
    for i in range(start, len(text)):
        char = text[i]
        if char in "([":
            depth += 1
        elif char in ")]":
            depth -= 1
        elif char == "{" and depth <= 0:
            return i
        elif char in "}=" and depth <= 0:
            return -1
    return -1
