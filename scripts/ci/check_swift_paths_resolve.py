#!/usr/bin/env python3
"""Fail when a path a Swift lint is keyed on names no existing file.

A lint whose constant, allowlist or baseline names a moved file checks nothing and still passes. Every ``App/...``
path in the apps/apple baselines and allowlists (``.*.json``, the ``file`` keys), in ``scripts/ci/*_allowlist.txt``
and in the string literals, path joins (``root / "App" / "Mac"``) and part tuples (``("App", "Chat", "Media")``) of
``scripts/ci/check_swift_*.py`` must resolve: a file exists at it, a folder there holds a file, or a glob matches
one.

Rule: paths-resolve (``where:line: paths-resolve: `path` matches no file``). Fix the key to the file's new path,
or delete it when the file is gone.

Run: python scripts/ci/check_swift_paths_resolve.py [apps_apple_root]
"""

from __future__ import annotations

import ast
import json
import os
import re
import sys
from collections.abc import Iterator
from pathlib import Path

APP = "App"
APP_PATH = re.compile(r"(?<![\w/.-])App(?:/[\w+.*-]+)*/?")
CI = Path(__file__).resolve().parent
FIX = "point it at the file's current path, or delete it when the file is gone"


def _has_file(path: Path) -> bool:
    if path.is_file():
        return True
    return path.is_dir() and any(files for _, _, files in os.walk(path))


def resolves(root: Path, rel: str) -> bool:
    rel = rel.rstrip("/.") or APP
    if "*" in rel:
        return any(path.is_file() for path in root.glob(rel))
    return _has_file(root / rel)


def text_paths(text: str) -> Iterator[str]:
    for match in APP_PATH.finditer(text):
        yield match.group(0)


def _json_file_values(node: object) -> Iterator[str]:
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "file" and isinstance(value, str):
                yield value
            else:
                yield from _json_file_values(value)
    elif isinstance(node, list):
        for item in node:
            yield from _json_file_values(item)


def _json_line(text: str, value: str) -> int:
    for form in (json.dumps(value), json.dumps(value).replace("/", "\\/")):
        index = text.find(form)
        if index >= 0:
            return text.count("\n", 0, index) + 1
    return 1


def _json_findings(root: Path) -> Iterator[tuple[str, int, str]]:
    for path in sorted(root.glob(".*.json")):
        text = path.read_text(encoding="utf-8-sig")
        for value in _json_file_values(json.loads(text)):
            for rel in text_paths(value):
                yield f"apps/apple/{path.name}", _json_line(text, value), rel


def _allowlist_findings(ci: Path) -> Iterator[tuple[str, int, str]]:
    for path in sorted(ci.glob("*_allowlist.txt")):
        for number, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
            if not line.lstrip().startswith("#"):
                for rel in text_paths(line):
                    yield f"scripts/ci/{path.name}", number, rel


def _join_chain(node: ast.BinOp) -> list[ast.expr]:
    parts: list[ast.expr] = []
    current: ast.expr = node
    while isinstance(current, ast.BinOp) and isinstance(current.op, ast.Div):
        parts.insert(0, current.right)
        current = current.left
    return [current, *parts]


def _literal(node: ast.expr) -> str | None:
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def _chain_path(chain: list[ast.expr]) -> str | None:
    values = [_literal(n) for n in chain]
    if APP not in values:
        return None
    run = []
    for value in values[values.index(APP):]:
        if value is None:
            break
        run.append(value)
    return "/".join(run)


def _parts_path(root: Path, nodes: list[ast.expr]) -> str | None:
    parts = [_literal(n) for n in nodes]
    if len(parts) < 2 or None in parts or parts[0].split("/")[0] != APP or "." in parts[0]:
        return None
    if any(part.startswith(APP) for part in parts[1:]) or all(resolves(root, part) for part in parts):
        return None
    return "/".join(parts)


def script_paths(root: Path, tree: ast.Module) -> Iterator[tuple[int, str, bool]]:
    consumed = {id(value) for node in ast.walk(tree) if isinstance(node, ast.JoinedStr) for value in node.values}
    joined: set[int] = set()
    for node in ast.walk(tree):
        path = None
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div) and id(node) not in joined:
            chain = _join_chain(node)
            joined.update(id(n) for n in ast.walk(node) if isinstance(n, ast.BinOp))
            path, members = _chain_path(chain), chain
        elif isinstance(node, ast.Tuple):
            path, members = _parts_path(root, node.elts), node.elts
        if path is not None:
            consumed.update(id(n) for n in members)
            yield node.lineno, path, True
    for node in ast.walk(tree):
        value = _literal(node) if isinstance(node, ast.expr) else None
        if value is not None and id(node) not in consumed:
            for rel in text_paths(value):
                yield node.lineno, rel, False


def _script_findings(root: Path, ci: Path) -> Iterator[tuple[str, int, str]]:
    for path in sorted(ci.glob("check_swift_*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
        for line, rel, _ in script_paths(root, tree):
            yield f"scripts/ci/{path.name}", line, rel


def scan(root: Path, ci: Path = CI) -> list[str]:
    if not (root / APP).is_dir():
        return []
    found = []
    seen: set[tuple[str, int, str]] = set()
    for where, line, rel in (*_json_findings(root), *_allowlist_findings(ci), *_script_findings(root, ci)):
        key = (where, line, rel)
        if key not in seen and not resolves(root, rel):
            seen.add(key)
            found.append(f"{where}:{line}: paths-resolve: `{rel}` matches no file under apps/apple; {FIX}")
    return found


def main(argv: list[str]) -> int:
    root = Path(argv[1]) if len(argv) > 1 else CI.parents[1] / "apps" / "apple"
    found = scan(root)
    for entry in found:
        print(entry)
    if found:
        print(f"\n{len(found)} unresolved Swift lint path(s). A lint keyed on a missing file checks nothing.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
