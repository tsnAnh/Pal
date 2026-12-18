#!/usr/bin/env python3
"""Report Swift files that sit outside their platform's home folder.

Inside every App module, shared files live at the module root, whole-file macOS code under some ``Mac/`` folder
and whole-file iOS code under some ``Phone/`` folder. A file is whole-file platform code when everything but its
imports and comments sits in one ``#if os(macOS)`` (or ``#if os(iOS)`` / ``#if !os(macOS)``) block with no
``#else``.

Rules (each finding is ``path:line: rule-id: message``):

* platform-home-mac: whole-file macOS code outside a ``Mac/`` folder.
* platform-home-phone: whole-file iOS code outside a ``Phone/`` folder.
* platform-home-shared: a file under ``Mac/`` or ``Phone/`` that also compiles for the other platform.

Report mode: findings print and the exit code stays 0 until the App split's last move lands.

Run: python scripts/ci/check_swift_platform_homes.py [apps_apple_root]
"""

from __future__ import annotations

import re
import sys
from enum import Enum
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from swift_files import swift_files


class Platform(Enum):
    MAC = "Mac"
    PHONE = "Phone"


OPENERS = {
    re.compile(r"#if\s+os\(macOS\)$"): Platform.MAC,
    re.compile(r"#if\s+os\(iOS\)$"): Platform.PHONE,
    re.compile(r"#if\s+!os\(macOS\)$"): Platform.PHONE,
}
FOLDER_RULES = {
    Platform.MAC: ("platform-home-mac", "whole-file macOS code lives under a Mac/ folder of its module"),
    Platform.PHONE: ("platform-home-phone", "whole-file iOS code lives under a Phone/ folder of its module"),
}
SHARED = ("platform-home-shared", "a file under {folder}/ also compiles for the other platform; wrap the whole file "
          "in {opener}, or move it to the module root")
OPENER_TEXT = {Platform.MAC: "#if os(macOS)", Platform.PHONE: "#if os(iOS)"}
IMPORT = re.compile(r"^(?:@\w+\s+)*import\s+\w")


def _code_lines(text: str) -> list[tuple[int, str]]:
    text = re.sub(r"/\*.*?\*/", lambda m: "\n" * m.group(0).count("\n"), text, flags=re.DOTALL)
    lines = []
    for number, line in enumerate(text.splitlines(), 1):
        code = re.sub(r"//.*$", "", line).strip()
        if code and not IMPORT.match(code):
            lines.append((number, code))
    return lines


def whole_file_platform(text: str) -> Platform | None:
    lines = _code_lines(text)
    if len(lines) < 2 or lines[-1][1] != "#endif":
        return None
    platform = next((p for pattern, p in OPENERS.items() if pattern.match(lines[0][1])), None)
    if platform is None:
        return None
    depth = 0
    for index, (_, code) in enumerate(lines):
        if code.startswith("#if"):
            depth += 1
        elif code.startswith("#endif"):
            depth -= 1
            if depth == 0 and index != len(lines) - 1:
                return None
        elif depth == 1 and code.startswith(("#else", "#elseif")):
            return None
    return platform


def _home(rel_parts: tuple[str, ...]) -> Platform | None:
    folders = [part for part in rel_parts[:-1] if part in {p.value for p in Platform}]
    return Platform(folders[-1]) if folders else None


def scan(root: Path) -> list[str]:
    found = []
    for path in swift_files(root, "App"):
        rel = path.relative_to(root)
        platform = whole_file_platform(path.read_text(encoding="utf-8-sig"))
        home = _home(rel.parts)
        if platform is not None and home != platform:
            rule, message = FOLDER_RULES[platform]
            found.append(f"{rel.as_posix()}:1: {rule}: {message}")
        elif home is not None and platform != home:
            rule, message = SHARED
            found.append(f"{rel.as_posix()}:1: {rule}: {message.format(folder=home.value, opener=OPENER_TEXT[home])}")
    return found


def main(argv: list[str]) -> int:
    root = Path(argv[1]) if len(argv) > 1 else Path(__file__).resolve().parents[2] / "apps" / "apple"
    found = scan(root)
    for entry in found:
        print(entry)
    if found:
        print(f"\n{len(found)} platform home finding(s), report mode: not blocking until the App split's last move lands.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
