#!/usr/bin/env python3
"""Fail when anything but ``ChatListScrollView.apply`` writes the chat list's scroll position.

The chat list is a native scroll view (``UIScrollView`` on iOS, ``NSScrollView`` with a flipped document on Mac) that
``ChatListLayout`` (PalKit) drives. It has ONE writer: ``ChatListCoordinator.layoutPass`` computes the offset from
``layout.offset`` and hands it to ``apply(documentHeight:insets:offset:)`` in ``App/Chat/ChatListSurface.swift``, the only
place that sets ``contentOffset`` or scrolls the clip view. Everything else in ``App/Chat/**/*.swift``,
``App/ChatView*.swift`` and ``App/Platform/ChatPlatform.swift`` only sends intents (``ChatListControl``).

* forbidden outside ``apply`` (and the Mac clip-view gate ``override func scroll(_ clipView:``, which only forwards a user
  scroll): ``scrollTo(``, ``ScrollViewProxy``, ``ScrollViewReader``, ``setContentOffset``, ``contentOffset =``,
  ``scroll(to:``, ``scroll(_:to:)``, ``scrollToVisible``, ``reflectScrolledClipView``;
* ``apply(documentHeight:`` is called only from ``ChatListCoordinator.swift``, and only that file reads ``layout.offset``: a
  second place that computes where the list sits is a second writer;
* ``contentOffset`` is read only in ``ChatListSurface.swift``;
* forbidden everywhere: ``scaleEffect(x: 1, y: -1`` (the flipped list), ``.contentMargins(`` (the mirrored composer
  inset; the composer rides ``palSafeAreaBar``), ``.scrollPosition(``, ``ScrollPosition(`` and ``.defaultScrollAnchor(``
  (SwiftUI scroll state that would sit next to the layout engine);
* the transcript is realized by ``ChatListView``, never a ``ForEach`` over ``model.rows`` (the whole transcript).

``scripts/ci/chat_scroll_single_writer_allowlist.txt`` waives a needle in one file for a list that is not the
transcript. One entry per line, ``path:needle -- reason``, the reason required. The per-line ``chat-scroll: ok``
marker does not apply to this rule.

Run: python scripts/ci/check_swift_chat_scroll_writer.py [apps_ios_root]
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from swift_files import swift_files

SURFACE = "App/Chat/ChatListSurface.swift"
COORDINATOR = "App/Chat/ChatListCoordinator.swift"
LIST_VIEW = "App/Chat/ChatTranscriptList.swift"
PLATFORM = "App/Platform/ChatPlatform.swift"
ALLOWLIST = Path(__file__).with_name("chat_scroll_single_writer_allowlist.txt")
FIX = ("let ChatListCoordinator.layoutPass compute the offset from ChatListLayout and apply(documentHeight:insets:offset:) "
       "in ChatListSurface.swift write it; send intents through ChatListControl")
OFFSET_FIX = "only ChatListCoordinator reads layout.offset and calls apply(documentHeight:); a second offset source is a second writer"
LOOP_FIX = "give the transcript to ChatListView through ChatListSource; a SwiftUI ForEach over model.rows lays out the whole transcript"
SCROLL_STATE_FIX = "the list is positioned by ChatListLayout alone; SwiftUI scroll state next to it is a second writer"
APPLY = re.compile(r"\bfunc apply\(documentHeight:")
CLIP_GATE = re.compile(r"\boverride func scroll\(_ clipView")
APPLY_CALL = re.compile(r"\.apply\(documentHeight:")
LAYOUT_OFFSET = re.compile(r"\blayout\.offset\b")
FULL_TRANSCRIPT_LOOP = re.compile(r"\bForEach\(\s*model\.rows\b")
STRING = re.compile(r'"(?:\\.|[^"\\])*"')
OFFSET_READ = re.compile(r"\bcontentOffset\b")
SCROLL_STATE = (
    (re.compile(r"\.scrollPosition\("), "a .scrollPosition"),
    (re.compile(r"\bScrollPosition\("), "a ScrollPosition"),
    (re.compile(r"\.defaultScrollAnchor\("), "a defaultScrollAnchor"),
)
WRITES = (
    (re.compile(r"\bscrollTo\("), "a programmatic scroll"),
    (re.compile(r"\bScrollViewProxy\b"), "a ScrollViewProxy"),
    (re.compile(r"\bScrollViewReader\b"), "a ScrollViewReader"),
    (re.compile(r"\bsetContentOffset\b"), "setContentOffset"),
    (re.compile(r"\bcontentOffset\s*=(?!=)"), "an assignment to contentOffset"),
    (re.compile(r"\bscroll\(to:"), "scroll(to:)"),
    (re.compile(r"\bscroll\(\s*[\w.]+\s*,\s*to:"), "scroll(_:to:)"),
    (re.compile(r"\bscrollToVisible\b"), "scrollToVisible"),
    (re.compile(r"\breflectScrolledClipView\b"), "reflectScrolledClipView"),
)
ANYWHERE = (
    (re.compile(r"scaleEffect\(x: 1, y: -1"), "the flipped list (scaleEffect(x: 1, y: -1)); the list is top-down"),
    (re.compile(r"\.contentMargins\("), "a mirrored composer inset (.contentMargins); the composer rides palSafeAreaBar(edge: .bottom)"),
)


@dataclass(frozen=True)
class Waiver:
    path: str
    needle: str
    reason: str
    line: int


def parse_allowlist(path: Path) -> tuple[list[Waiver], list[str]]:
    waivers: list[Waiver] = []
    errors: list[str] = []
    if not path.is_file():
        return waivers, errors
    for number, raw in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        entry = raw.strip()
        if not entry or entry.startswith("#"):
            continue
        where = f"{path.name}:{number}"
        spec, separator, reason = entry.partition(" -- ")
        target, colon, needle = spec.partition(":")
        if not separator or not reason.strip():
            errors.append(f"{where}: allowlist entry needs a reason: `path:needle -- reason`")
        elif not colon or not target.strip() or not needle.strip():
            errors.append(f"{where}: allowlist entry needs `path:needle` before ` -- `")
        else:
            waivers.append(Waiver(target.strip(), needle.strip(), reason.strip(), number))
    return waivers, errors


def chat_files(root: Path) -> list[Path]:
    found = set(swift_files(root, "App/Chat"))
    found.update((root / "App").glob("ChatView*.swift"))
    platform = root / PLATFORM
    if platform.is_file():
        found.add(platform)
    return sorted(found)


def code_lines(text: str) -> list[tuple[int, str, str]]:
    result = []
    for number, raw in enumerate(text.splitlines(), 1):
        code = STRING.sub('""', raw).split("//", 1)[0]
        result.append((number, raw, code))
    return result


def body_lines(lines: list[tuple[int, str, str]], opening: re.Pattern[str]) -> set[int]:
    inside: set[int] = set()
    depth = 0
    open_body = False
    tracking = False
    for number, _, code in lines:
        if not tracking and opening.search(code):
            tracking = True
        if tracking:
            inside.add(number)
            depth += code.count("{") - code.count("}")
            open_body = open_body or "{" in code
            if open_body and depth <= 0:
                tracking = False
                open_body = False
                depth = 0
    return inside


def surface_findings(root: Path) -> list[str]:
    surface = root / SURFACE
    coordinator = root / COORDINATOR
    found = []
    if not surface.is_file() or not APPLY.search(surface.read_text(encoding="utf-8-sig")):
        found.append(f"{SURFACE}:1: the list surface has no apply(documentHeight:insets:offset:), the one scroll writer; {FIX}")
    if not coordinator.is_file() or not LAYOUT_OFFSET.search(coordinator.read_text(encoding="utf-8-sig")):
        found.append(f"{COORDINATOR}:1: the layout pass no longer reads layout.offset; {FIX}")
    return found


def scan(root: Path, allowlist: Path = ALLOWLIST) -> list[str]:
    waivers, found = parse_allowlist(allowlist)
    used: set[Waiver] = set()

    def report(rel: str, number: int, raw: str, what: str, fix: str = FIX) -> None:
        for waiver in waivers:
            if waiver.path == rel and waiver.needle in raw:
                used.add(waiver)
                return
        found.append(f"{rel}:{number}: {what}; {fix}")

    for path in chat_files(root):
        rel = path.relative_to(root).as_posix()
        lines = code_lines(path.read_text(encoding="utf-8-sig"))
        writer = body_lines(lines, APPLY) | body_lines(lines, CLIP_GATE) if rel == SURFACE else set()
        for number, raw, code in lines:
            flagged = False
            if rel == LIST_VIEW and FULL_TRANSCRIPT_LOOP.search(code):
                report(rel, number, raw, "the transcript ForEach over model.rows (the whole transcript)", LOOP_FIX)
                flagged = True
            if rel != COORDINATOR and LAYOUT_OFFSET.search(code):
                report(rel, number, raw, "a read of layout.offset outside ChatListCoordinator.swift", OFFSET_FIX)
                flagged = True
            if rel != COORDINATOR and APPLY_CALL.search(code):
                report(rel, number, raw, "a call to apply(documentHeight:) outside ChatListCoordinator.swift", OFFSET_FIX)
                flagged = True
            if number not in writer:
                for pattern, what in WRITES:
                    if pattern.search(code):
                        report(rel, number, raw, what)
                        flagged = True
                        break
            for pattern, what in ANYWHERE:
                if pattern.search(code):
                    report(rel, number, raw, what)
                    flagged = True
            for pattern, what in SCROLL_STATE:
                if pattern.search(code):
                    report(rel, number, raw, what, SCROLL_STATE_FIX)
                    flagged = True
            if not flagged and rel != SURFACE and OFFSET_READ.search(code):
                report(rel, number, raw, "a read of contentOffset outside ChatListSurface.swift")
    found.extend(surface_findings(root))
    for waiver in waivers:
        if waiver not in used:
            found.append(f"{allowlist.name}:{waiver.line}: allowlist entry {waiver.path}:{waiver.needle} matches nothing; delete it")
    return found


def main(argv: list[str]) -> int:
    root = Path(argv[1]) if len(argv) > 1 else Path(__file__).resolve().parents[2] / "apps" / "apple"
    if not (root / "App" / "Chat").is_dir():
        return 0
    found = scan(root)
    for entry in found:
        print(entry)
    if found:
        print(f"\n{len(found)} chat scroll writer finding(s). The chat list has one scroll writer: {FIX}.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
