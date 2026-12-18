"""Fail when a landed App split move map still has old paths in the tree (``split.py check``).

A tree without the Pal app has no maps to check, so it passes.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SPLIT = REPO / "apps" / "apple" / "Scripts" / "split" / "split.py"


def main() -> int:
    if not SPLIT.is_file():
        print("swift-split-maps: no App split lever in this tree")
        return 0
    spec = importlib.util.spec_from_file_location("apple_split", SPLIT)
    if spec is None or spec.loader is None:
        print(f"swift-split-maps: cannot load {SPLIT.relative_to(REPO)}", file=sys.stderr)
        return 2
    split = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = split
    spec.loader.exec_module(split)
    return split.main(["--repo", str(REPO), "check"])


if __name__ == "__main__":
    raise SystemExit(main())
