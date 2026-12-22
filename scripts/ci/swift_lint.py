#!/usr/bin/env python3
"""Lint the Swift files a change touches: the pinned SwiftLint plus the Swift guards.

Only files changed against the merge-base are judged, and SwiftLint reads
``apps/apple/.swiftlint-baseline.json``, so violations already on main never fail; a new one in a
changed file does. A file_length, type_body_length or function_body_length finding also passes while its count
stays at or below the baselined count for the same file, rule and declaration, so a shrinking oversized unit never
needs a re-baseline; growth fails. The pinned binary is found in the cache or downloaded and checked by sha256.

    python scripts/ci/swift_lint.py                          # working tree vs merge-base with origin/main
    python scripts/ci/swift_lint.py --base A --head B        # any two revisions (scripts/check passes these)
    python scripts/ci/swift_lint.py --stop-hook              # Claude Code Stop hook: exit 2 blocks finishing
    python scripts/ci/swift_lint.py --write-baseline         # re-baseline (owner review only)

Exit codes: 0 = clean or no Swift change, 1 = violations, 2 = SwiftLint not run (see message).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from scripts.code_health import gitio

VERSION = "0.63.2"
_RELEASE = f"https://github.com/realm/SwiftLint/releases/download/{VERSION}/"
# (os, machine) -> (asset, sha256, member). The Linux static build needs no Swift toolchain.
PINS = {
    ("Linux", "x86_64"): ("swiftlint_linux_amd64.zip",
                          "dd1017cfd20a1457f264590bcb5875a6ee06cd75b9a9d4f77cd43a552499143b",
                          "swiftlint-static"),
    ("Linux", "aarch64"): ("swiftlint_linux_arm64.zip",
                           "104dedff762157f5cff7752f1cc2a289b60f3ea677e72d651c6f3a3287fdd948",
                           "swiftlint-static"),
    ("Darwin", "x86_64"): ("portable_swiftlint.zip",
                           "c59a405c85f95b92ced677a500804e081596a4cae4a6a485af76065557d6ed29", "swiftlint"),
    ("Darwin", "arm64"): ("portable_swiftlint.zip",
                          "c59a405c85f95b92ced677a500804e081596a4cae4a6a485af76065557d6ed29", "swiftlint"),
}
IOS = "apps/apple"
CONFIG = ".swiftlint.yml"
BASELINE = ".swiftlint-baseline.json"
GUARDS = ("scripts/ci/check_swift_brand.py", "scripts/ci/check_swift_nav_chrome.py",
          "scripts/ci/check_swift_bot_tint.py", "scripts/ci/check_swift_chat_drop.py", "scripts/ci/check_swift_chat_scroll.py", "scripts/ci/check_swift_chat_row_alignment.py", "scripts/ci/check_swift_mac_layout.py", "scripts/ci/check_swift_glass.py",
          "scripts/ci/check_swift_image_viewer.py", "scripts/ci/check_swift_media_preview.py", "scripts/ci/check_swift_force_binding.py", "scripts/ci/check_swift_connection_card.py", "scripts/ci/check_swift_bot_settings.py", "scripts/ci/check_swift_perf.py", "scripts/ci/check_swift_fault_details.py",
          "scripts/ci/check_swift_icon_tint.py", "scripts/ci/check_swift_connect_palette.py", "scripts/ci/check_swift_glass_input.py", "scripts/ci/check_swift_platform_parity.py")
FIX = "python scripts/ci/swift_lint.py --fetch"
COUNTED_RULES = frozenset({"file_length", "type_body_length", "function_body_length"})
COUNT = re.compile(r"currently (?:contains|spans) (\d+)")


class NotRun(RuntimeError):
    pass


def _cache_dir() -> Path:
    if sys.platform == "darwin":
        root = Path.home() / "Library" / "Caches"
    else:
        root = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    return root / "pal-swiftlint" / VERSION


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def resolve_binary(cache: Path | None = None) -> Path:
    key = (platform.system(), platform.machine())
    if key not in PINS:
        raise NotRun(f"no pinned SwiftLint {VERSION} build for {key[0]} {key[1]}")
    asset, sha, member = PINS[key]
    binary = (cache or _cache_dir()) / member
    if binary.is_file():
        return binary
    binary.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=binary.parent) as tmp:
        archive = Path(tmp) / asset
        try:
            with urllib.request.urlopen(_RELEASE + asset, timeout=120) as resp, archive.open("wb") as out:
                shutil.copyfileobj(resp, out)
        except OSError as exc:
            raise NotRun(f"could not download SwiftLint {VERSION} ({exc}); retry with `{FIX}`") from exc
        if _sha256(archive) != sha:
            raise NotRun(f"SwiftLint {VERSION} download failed its sha256 check; retry with `{FIX}`")
        with zipfile.ZipFile(archive) as zf:
            extracted = Path(zf.extract(member, tmp))
        extracted.chmod(0o755)
        os.replace(extracted, binary)
    return binary


def changed_swift(root: Path, base: str | None, head: str | None) -> list[str]:
    base = base or gitio.default_base(root, head if head and gitio.commit_or_none(root, head) else "HEAD")
    changes = [c for c in gitio.changed_files(root, base, head)
               if c.new and c.new.startswith(IOS + "/") and c.new.endswith(".swift")
               and (root / c.new).is_file() and "/.build/" not in c.new]
    renamed = [c for c in changes if c.status == "R" and c.old]
    unchanged = {c.new for c, before, after in zip(renamed, _blob_ids(root, base, [c.old for c in renamed]),
                                                    _blob_ids(root, head, [c.new for c in renamed]))
                 if before == after}
    return sorted({c.new for c in changes} - unchanged)


def _blob_ids(root: Path, tree: str | None, paths: list[str]) -> list[str]:
    if not paths:
        return []
    if tree is None:
        cmd, lines = ["git", "hash-object", "--stdin-paths"], paths
    else:
        cmd, lines = ["git", "cat-file", "--batch-check=%(objectname)"], [f"{tree}:{p}" for p in paths]
    out = subprocess.run(cmd, cwd=root, input="\n".join(lines) + "\n", capture_output=True, text=True, encoding="utf-8",
                         timeout=120, check=True).stdout
    return out.splitlines()


def _swiftlint(binary: Path, root: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
    # SourceKit exists only on a Mac; turning it off everywhere makes every host run one rule set.
    env = {**os.environ, "SWIFTLINT_DISABLE_SOURCEKIT": "1"}
    return subprocess.run([str(binary), "lint", "--quiet", "--strict", "--no-cache", "--config", CONFIG, *args],
                          cwd=root / IOS, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL,
                          timeout=600, check=False)


def _declaration(rule: str, text: str) -> str:
    return "" if rule == "file_length" else text.strip()


def _count(reason: str) -> int | None:
    match = COUNT.search(reason)
    return int(match.group(1)) if match else None


def _relative(ios: Path, file: str) -> str:
    path = Path(file)
    return path.resolve().relative_to(ios.resolve()).as_posix() if path.is_absolute() else path.as_posix()


def _baselined_counts(ios: Path) -> dict[tuple[str, str, str], int]:
    path = ios / BASELINE
    entries = json.loads(path.read_text(encoding="utf-8-sig")) if path.is_file() else []
    counts: dict[tuple[str, str, str], int] = {}
    for entry in entries:
        violation = entry["violation"]
        rule, count = violation["ruleIdentifier"], _count(violation["reason"])
        if rule in COUNTED_RULES and count is not None:
            key = (_relative(ios, violation["location"]["file"]), rule, _declaration(rule, entry.get("text", "")))
            counts[key] = max(count, counts.get(key, 0))
    return counts


def _line_text(path: Path, line: int) -> str:
    lines = path.read_text(encoding="utf-8-sig").splitlines() if path.is_file() else []
    return lines[line - 1] if 0 < line <= len(lines) else ""


def _within_baseline(ios: Path, violation: dict, counts: dict[tuple[str, str, str], int]) -> bool:
    rule, count = violation["rule_id"], _count(violation["reason"])
    if rule not in COUNTED_RULES or count is None:
        return False
    path = ios / violation["file"]
    rel = _relative(ios, str(path))
    declaration = _declaration(rule, _line_text(path, violation["line"]))
    baselined = counts.get((rel, rule, declaration), counts.get((rel, rule, "")))
    return baselined is not None and count <= baselined


def _format(ios: Path, violation: dict) -> str:
    rel = _relative(ios, str(ios / violation["file"]))
    return (f"{IOS}/{rel}:{violation['line']}:{violation.get('character') or 1}: {violation['severity'].lower()}: "
            f"{violation['type']} Violation: {violation['reason']} ({violation['rule_id']})")


def _swiftlint_findings(root: Path, rel: list[str], binary: Path) -> tuple[bool, list[str]]:
    proc = _swiftlint(binary, root, ["--reporter", "json", "--baseline", BASELINE, *rel])
    if proc.returncode not in (0, 2):
        return True, [proc.stdout.strip(), proc.stderr.strip()]
    ios = root / IOS
    counts = _baselined_counts(ios)
    left = [_format(ios, v) for v in json.loads(proc.stdout or "[]") if not _within_baseline(ios, v, counts)]
    return bool(left), left


def lint(root: Path, files: list[str], binary: Path) -> tuple[int, str]:
    rel = [p[len(IOS) + 1:] for p in files]
    failed, report = _swiftlint_findings(root, rel, binary)
    for guard in GUARDS:
        argv = [sys.executable, str(root / guard), str(root / IOS)]
        g = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           stdin=subprocess.DEVNULL, timeout=300, check=False)
        if g.returncode != 0:
            failed = True
            report.append((g.stdout + g.stderr).strip())
    return (1 if failed else 0), "\n".join(r for r in report if r)


def run(root: Path, base: str | None, head: str | None, binary: Path | None = None) -> tuple[int, str]:
    if os.environ.get("GITHUB_ACTIONS") == "true":
        return 0, "swift-lint: not run in CI by design; the session-end gate and pre-push hook own SwiftLint"
    files = changed_swift(root, base, head)
    if not files:
        return 0, "swift-lint: no changed Swift files"
    try:
        binary = binary or resolve_binary()
    except NotRun as exc:
        return 2, f"swift-lint NOT RUN: {exc}"
    code, report = lint(root, files, binary)
    head_line = f"swift-lint: {len(files)} changed Swift file(s), SwiftLint {VERSION}"
    return code, f"{head_line}: {'ok' if code == 0 else 'FAILED'}\n{report}".rstrip()


def stop_hook(stdin: str, root: Path) -> int:
    try:
        payload = json.loads(stdin or "{}")
    except json.JSONDecodeError:
        payload = {}
    if payload.get("stop_hook_active"):
        return 0
    code, report = run(root, None, None)
    if code == 0:
        return 0
    print(f"{report}\nFix these before finishing, then rerun `python scripts/check --only swift-lint`.",
          file=sys.stderr)
    return 2


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base")
    parser.add_argument("--head")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--stop-hook", action="store_true")
    mode.add_argument("--fetch", action="store_true", help="download and verify the pinned binary")
    mode.add_argument("--write-baseline", action="store_true")
    args = parser.parse_args(argv)
    root = Path(gitio.git(Path.cwd(), "rev-parse", "--show-toplevel").strip())
    if args.stop_hook:
        return stop_hook(sys.stdin.read(), root)
    try:
        if args.fetch:
            print(resolve_binary())
            return 0
        if args.write_baseline:
            proc = _swiftlint(resolve_binary(), root, ["--write-baseline", BASELINE, "."])
            return 0 if proc.returncode in (0, 2) else proc.returncode
    except NotRun as exc:
        print(f"swift-lint NOT RUN: {exc}", file=sys.stderr)
        return 2
    code, report = run(root, args.base, args.head)
    print(report)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
