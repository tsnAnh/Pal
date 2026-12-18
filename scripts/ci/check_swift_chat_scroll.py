#!/usr/bin/env python3
"""Fail when the chat list can scroll or sit sideways, or can open empty.

The chat list scrolls vertically only. ``App/Chat/ChatListSurface.swift`` keeps it there:

* on iOS the content size is as wide as the scroll view (``CGSize(width: bounds.width``), so there is nothing to pan sideways;
* on Mac the scroller is vertical only (``hasHorizontalScroller = false``) and the document is as wide as the clip view
  (``width: contentView.bounds.width``);
* every offset the surface writes (``contentOffset =``, ``scroll(to:``) carries ``x: 0``; the Mac clip-view gate only forwards a user scroll with ``super.scroll``. A justified exception carries
  ``chat-scroll: ok`` on the line. Wide row content (table, code, image) scrolls inside its own horizontal ScrollView.

And a chat that has had rows never shows an empty list again:

* nothing under ``App/`` assigns an empty array to the chat model's ``rows``, ``rowIDs`` or ``rowsNewestFirst`` or
  publishes one, and ``acceptsSnapshot`` in ``App/ChatModel+Open.swift`` refuses an empty snapshot unless it
  ``provesEmptyConversation``. A justified exception carries ``chat-rows: ok`` on the line;
* every chat route gets its model from ``ChatModelCache`` (``App/Chat/ChatModelCache.swift``), which keeps the rows of a
  chat for the session; ``ChatModel(`` is built nowhere else under ``App/``.

Run: python scripts/ci/check_swift_chat_scroll.py [apps_ios_root]
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from swift_files import swift_files

OPT_OUT = "chat-scroll: ok"
ROWS_OPT_OUT = "chat-rows: ok"
MODEL_CACHE = "App/Chat/ChatModelCache.swift"
MODEL_OPEN = "App/ChatModel+Open.swift"
MODEL_BUILD = re.compile(r"(?<![A-Za-z0-9_.])ChatModel\(")
EMPTY_ROWS = re.compile(
    r"(?<![A-Za-z0-9_])(?:self\.)?(?:rows|rowIDs|rowsNewestFirst)\s*=\s*\[\s*\]"
    r"|\bpublish\(\s*\[\s*\]\s*\)"
    r"|assignIfChanged\(\s*\\\.(?:rows|rowIDs|rowsNewestFirst)\s*,\s*\[\s*\]"
)
ACCEPTS = re.compile(r"func acceptsSnapshot\(")
EMPTY_GUARD = "provesEmptyConversation"
UNCACHED_FIX = ("a chat model built outside ChatModelCache loses the rows of the chat on every switch, "
                "and the pane starts empty; get it from ChatModelCache.model(for:links:roster:)")
EMPTIED_FIX = ("a chat that has had rows must never publish an empty list; keep the last-known rows until a snapshot proves the "
               "conversation is empty (ChatModel.acceptsSnapshot, provesEmptyConversation)")
GUARD_FIX = "acceptsSnapshot no longer refuses an empty snapshot that does not provesEmptyConversation; a chat with rows would go blank"
SURFACE = "App/Chat/ChatListSurface.swift"
OFFSET_WRITE = re.compile(r"\bcontentOffset\s*=(?!=)|\bscroll\(to:|(?<!super\.)\bscroll\(\s*[\w.]+\s*,\s*to:")
ZERO_X = re.compile(r"\bx:\s*0\b")
IOS_WIDTH = "CGSize(width: bounds.width"
MAC_NO_SCROLLER = "hasHorizontalScroller = false"
MAC_DOCUMENT_WIDTH = "width: contentView.bounds.width"
FIX = ("Scroll the chat list on the vertical axis only: keep ChatListSurface.swift's content as wide as the scroll view, "
       "the Mac horizontal scroller off, and every offset it writes at x: 0.")
OFFSET_X_FIX = "an offset written without x: 0 can move the list sideways; write CGPoint(x: 0, y: ...)"
IOS_FIX = "the iOS content size is not pinned to the scroll view width; build it with CGSize(width: bounds.width, ...) inside #if os(iOS)"
MAC_FIX = ("the Mac list is not vertical only; set hasHorizontalScroller = false and give the document width: contentView.bounds.width "
           "inside the macOS build")
CONDITIONAL = re.compile(r"^\s*#(if|elseif|else|endif)\b(.*)$")
OS_TEST = re.compile(r"\bos\((\w+)\)")


def _holds(condition: str, target: str) -> bool:
    expr = OS_TEST.sub(lambda m: "T" if m.group(1) == target else "F", condition)
    expr = re.sub(r"\b(?:canImport|targetEnvironment|swift|compiler)\([^)]*\)|\b[A-Z_]{3,}\b", "F", expr)
    tokens = re.findall(r"&&|\|\||!|\(|\)|T|F", expr)
    position = 0

    def peek() -> str:
        return tokens[position] if position < len(tokens) else ""

    def take() -> str:
        nonlocal position
        position += 1
        return tokens[position - 1]

    def either() -> bool:
        value = both()
        while peek() == "||":
            take()
            value = both() or value
        return value

    def both() -> bool:
        value = unary()
        while peek() == "&&":
            take()
            value = unary() and value
        return value

    def unary() -> bool:
        token = take() if peek() else "F"
        if token == "!":
            return not unary()
        if token == "(":
            value = either()
            if peek() == ")":
                take()
            return value
        return token == "T"

    return either()


def active_lines(text: str, target: str) -> list[tuple[int, str]]:
    frames: list[list[bool]] = []
    active = []
    for number, line in enumerate(text.splitlines(), 1):
        directive = CONDITIONAL.match(line)
        if directive:
            kind, rest = directive.groups()
            if kind == "if":
                frames.append([_holds(rest, target), _holds(rest, target)])
            elif kind == "elseif" and frames:
                taken = frames[-1][1]
                frames[-1][0] = not taken and _holds(rest, target)
                frames[-1][1] = taken or frames[-1][0]
            elif kind == "else" and frames:
                frames[-1][0] = not frames[-1][1]
                frames[-1][1] = True
            elif kind == "endif" and frames:
                frames.pop()
            continue
        if all(frame[0] for frame in frames):
            active.append((number, line))
    return active


def scan(root: Path) -> list[str]:
    found = _rows_kept(root)
    surface = root / SURFACE
    if surface.is_file():
        text = surface.read_text(encoding="utf-8-sig")
        found.extend(_horizontal_axis(text))
    return found


def _horizontal_axis(text: str) -> list[str]:
    found = []
    for number, line in enumerate(text.splitlines(), 1):
        if OPT_OUT not in line and OFFSET_WRITE.search(line) and not ZERO_X.search(line):
            found.append(f"{SURFACE}:{number}: {OFFSET_X_FIX}")
    if not any(IOS_WIDTH in line for _, line in active_lines(text, "iOS")):
        found.append(f"{SURFACE}:1: {IOS_FIX}")
    mac = [line for _, line in active_lines(text, "macOS")]
    if not any(MAC_NO_SCROLLER in line for line in mac) or not any(MAC_DOCUMENT_WIDTH in line for line in mac):
        found.append(f"{SURFACE}:1: {MAC_FIX}")
    return found


def _rows_kept(root: Path) -> list[str]:
    found = []
    for path in swift_files(root, "App"):
        rel = path.relative_to(root).as_posix()
        text = path.read_text(encoding="utf-8-sig")
        is_model = path.name.startswith("ChatModel") and rel != MODEL_CACHE
        for number, line in enumerate(text.splitlines(), 1):
            code = line.split("//", 1)[0]
            if ROWS_OPT_OUT in line:
                continue
            if rel != MODEL_CACHE and MODEL_BUILD.search(code):
                found.append(f"{rel}:{number}: {UNCACHED_FIX}")
            if is_model and EMPTY_ROWS.search(code):
                found.append(f"{rel}:{number}: {EMPTIED_FIX}")
        if rel == MODEL_OPEN:
            accepts = ACCEPTS.search(text)
            body = text[accepts.start():text.find("\n    }\n", accepts.start())] if accepts else ""
            if not accepts or EMPTY_GUARD not in body:
                found.append(f"{rel}:{text[:accepts.start()].count(chr(10)) + 1 if accepts else 1}: {GUARD_FIX}")
    return found


def main(argv: list[str]) -> int:
    root = Path(argv[1]) if len(argv) > 1 else Path(__file__).resolve().parents[2] / "apps" / "apple"
    found = scan(root)
    for entry in found:
        print(entry)
    if found:
        print(f"\n{len(found)} chat scroll finding(s). {FIX}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
