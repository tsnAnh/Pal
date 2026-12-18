from __future__ import annotations

import os
from pathlib import Path

BUILD_DIRS = frozenset({".build", ".swiftpm"})
ROOT_BUILD_DIRS = frozenset({"build", "DerivedData"})
MAC = "Mac"


def _walk(root: Path, base: Path) -> list[Path]:
    found = []
    for folder, dirs, files in os.walk(base):
        here = Path(folder)
        dirs[:] = [d for d in dirs if d not in BUILD_DIRS and not (here == root and d in ROOT_BUILD_DIRS)]
        found.extend(here / name for name in files if name.endswith(".swift"))
    return sorted(found)


def swift_files(root: Path, *bases: str) -> list[Path]:
    return [path for base in (bases or ("",)) for path in _walk(root, root / base)]


def mac_swift_files(root: Path) -> list[Path]:
    app = root / "App"
    return [path for path in swift_files(root, "App") if MAC in path.relative_to(app).parts[:-1]]
