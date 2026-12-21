"""Which CI jobs a change selects, and which paths each check reads.

Run: python3 scripts/ci/ci_paths.py --base REV [--head REV]   # key=value lines for $GITHUB_OUTPUT
     python3 scripts/ci/ci_paths.py --checks ios-guards        # the --only list for scripts/check

Globs use fnmatch, so ``*`` also matches ``/``. A job's rules are read in order and the last
matching rule wins; a path no rule matches does not select the job.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from fnmatch import fnmatchcase

import python_test_slices

Rule = tuple[str, bool]

_RUN_EVERYTHING: tuple[Rule, ...] = ((".github/*", True), ("scripts/check", True))
_OUTSIDE_IOS: tuple[Rule, ...] = (("*", True), ("apps/apple/*", False))
_PROVIDER_LOGOS: tuple[Rule, ...] = (("apps/apple/Design/ProviderLogos/*", True),
                                     ("apps/apple/App/Assets.xcassets/ProviderLogos/*", True))
_CONNECTOR_LOGOS: tuple[Rule, ...] = (("apps/apple/Design/ConnectorLogos/*", True),
                                      ("apps/apple/App/Assets.xcassets/ConnectorLogos/*", True),
                                      ("apps/apple/App/ConnectApps/*.swift", True),
                                      ("hermes_cli/data/pal_connectors.yaml", True))

JOB_RULES: dict[str, tuple[Rule, ...]] = {
    "python": (*_OUTSIDE_IOS, ("apps/apple/*.py", True), *_PROVIDER_LOGOS, *_CONNECTOR_LOGOS, *_RUN_EVERYTHING),
    "python-tests": (("*", True),),
    "ios-guards": (("apps/apple/*", True), *_RUN_EVERYTHING),
    "swift": (("apps/apple/*", True), (".github/workflows/python.yml", True), ("scripts/ci/swift_test.py", True)),
    "faker-kit": ((".claude/skills/*", True), (".agents/skills/*", True),
                  ("scripts/link-skills.sh", True), *_RUN_EVERYTHING),
}

_PY = ("*.py", "*.pyi", "*.pyw")
CHECK_READS: dict[str, tuple[Rule, ...]] = {
    **{name: tuple((g, True) for g in _PY) for name in (
        "footguns", "detached-spawns", "install-root", "config-writers", "config-readers", "dotenv-readers",
        "os-marker-fakes", "cron-home-arg", "lazy-deps", "ruff", "health",
        # Upstream guards merged by the sync that read Python sources only.
        "backend-imports", "tool-discovery", "profile-create-entry", "commitment-writers")},
    "packaged-imports": (*((g, True) for g in _PY), ("pyproject.toml", True)),
    "shims": (*((g, True) for g in _PY), ("pyproject.toml", True), (".gitattributes", True)),
    "line-endings": (("*", True),),
    "dockerfile-downloads": (("Dockerfile", True), ("*/Dockerfile", True), ("*.Dockerfile", True)),
    "shebangs": (("*", True),),
    "no-tmp": tuple((f"*.{ext}", True) for ext in (
        "py", "sh", "bash", "ts", "tsx", "js", "mjs", "cjs", "md", "mdx", "txt", "yaml", "yml",
        "json", "toml")),
    "agents-md": (("AGENTS.md", True), ("*/AGENTS.md", True)),
    "agent-text-refs": (*((g, True) for g in _PY), ("AGENTS.md", True), ("*/AGENTS.md", True), ("CLAUDE.md", True),
                        (".agents/skills/*", True), ("apps/apple/UITests/*.swift", True)),
    "test-platform-skips": (*((g, True) for g in _PY), ("scripts/ci/test_platform_skips_baseline.json", True)),
    "case-collisions": (("*", True),),
    "profile-archives": (("*", True),),
    "blob-size": (("*", True),),
    "provider-logos": (*((g, True) for g in _PY), *_PROVIDER_LOGOS),
    "connector-logos": (*((g, True) for g in _PY), *_CONNECTOR_LOGOS),
    "swift-brand": (("apps/apple/*.swift", True),),
    "swift-nav-chrome": (("apps/apple/*.swift", True),),
    "swift-bot-tint": (("apps/apple/*.swift", True),),
    "swift-chat-drop": (("apps/apple/*.swift", True),),
    "swift-chat-scroll": (("apps/apple/*.swift", True),),
    "chat-scroll-single-writer": (("apps/apple/*.swift", True), ("scripts/ci/check_swift_chat_scroll_writer.py", True),
                                  ("scripts/ci/chat_scroll_single_writer_allowlist.txt", True)),
    "swift-scroll-gesture": (("apps/apple/*.swift", True),),
    "swift-chat-row-alignment": (("apps/apple/*.swift", True),),
    "swift-mac-layout": (("apps/apple/*.swift", True),),
    "swift-modal-size": (("apps/apple/*.swift", True),),
    "swift-esc-dismiss": (("apps/apple/*.swift", True), ("scripts/ci/esc_dismiss_allowlist.txt", True)),
    "swift-glass": (("apps/apple/*.swift", True), ("apps/apple/.glass-lint-baseline.json", True)),
    "swift-icon-tint": (("apps/apple/*.swift", True), ("scripts/ci/swift_icon_tint_allowlist.txt", True)),
    "swift-connect-palette": (("apps/apple/*.swift", True), ("scripts/ci/check_swift_connect_palette.py", True)),
    "swift-glass-input": (("apps/apple/*.swift", True), ("scripts/ci/check_swift_glass.py", True),
                          ("scripts/ci/check_swift_glass_input.py", True), ("scripts/ci/glass_input_allowlist.txt", True)),
    "swift-input-writes": (("apps/apple/*.swift", True), ("scripts/ci/check_swift_glass.py", True),
                           ("scripts/ci/check_swift_input_writes.py", True)),
    "swift-image-viewer": (("apps/apple/*.swift", True),),
    "swift-media-preview": (("apps/apple/*.swift", True),),
    "swift-force-binding": (("apps/apple/*.swift", True),),
    "swift-web-surface": (("apps/apple/*.swift", True),),
    "swift-connection-card": (("apps/apple/*.swift", True),),
    "swift-bot-settings": (("apps/apple/*.swift", True),),
    "swift-perf": (("apps/apple/*.swift", True), ("apps/apple/.perf-lint-*.json", True)),
    "swift-fault-details": (("apps/apple/*.swift", True), ("scripts/ci/swift_fault_details_allowlist.txt", True)),
    "swift-entitlements": (("apps/apple/project.yml", True), ("apps/apple/*.entitlements", True)),
    "swift-paths-resolve": (("apps/apple/*", True), ("scripts/ci/check_swift_*.py", True), ("scripts/ci/*_allowlist.txt", True)),
    "swift-platform-homes": (("apps/apple/*.swift", True),),
    "swift-platform-parity": (("apps/apple/*.swift", True), ("apps/apple/.platform-parity.json", True),
                              ("scripts/ci/check_swift_platform_homes.py", True), ("scripts/ci/swift_source.py", True)),
    "swift-split-maps": (("apps/apple/*", True), ("scripts/ci/*", True), (".github/workflows/*", True), ("AGENTS.md", True),
                         ("*/AGENTS.md", True), (".agents/skills/*", True), ("website/docs/*", True)),
    "swift-lint": (("apps/apple/*.swift", True), ("apps/apple/.swiftlint*", True)),
    "pal-nous-boundary": (*((g, True) for g in _PY), ("apps/apple/*.swift", True)),
    "connector-names": (("hermes_cli/data/pal_connectors.yaml", True), ("scripts/ci/connector_names_allowlist.txt", True),
                        ("scripts/ci/check_connector_names.py", True)),
    "python-tests": (("*", True),),
}

ALL_CHECKS = tuple(name for name in CHECK_READS if name != "python-tests")
JOB_CHECKS: dict[str, tuple[str, ...]] = {
    "python": ALL_CHECKS,
    "python-tests": ("python-tests",),
    "ios-guards": ("shebangs", "no-tmp", "agents-md", "agent-text-refs", "case-collisions", "profile-archives", "line-endings",
                   "blob-size", "swift-brand", "swift-nav-chrome", "swift-bot-tint", "swift-chat-drop", "swift-chat-scroll", "chat-scroll-single-writer", "swift-scroll-gesture", "swift-chat-row-alignment", "swift-mac-layout", "swift-modal-size", "swift-esc-dismiss", "swift-glass",
                   "swift-icon-tint", "swift-connect-palette", "swift-glass-input", "swift-input-writes", "swift-image-viewer", "swift-media-preview", "swift-force-binding", "swift-web-surface", "swift-connection-card", "swift-bot-settings", "swift-perf", "swift-fault-details", "swift-entitlements", "swift-paths-resolve", "swift-platform-homes", "swift-platform-parity", "swift-split-maps", "swift-lint",
                   "pal-nous-boundary"),
    "swift": (),
    "faker-kit": (),
}


def matches(rules: tuple[Rule, ...], path: str) -> bool:
    selected = False
    for glob, include in rules:
        if fnmatchcase(path, glob):
            selected = include
    return selected


def selected_jobs(paths: list[str] | None) -> dict[str, bool]:
    """``None`` means the change set is unknown, which runs everything."""
    if paths is None:
        return dict.fromkeys(JOB_RULES, True)
    return {job: any(matches(rules, p) for p in paths) for job, rules in JOB_RULES.items()}


def changed_paths(base: str, head: str) -> list[str] | None:
    if not base or set(base) == {"0"}:
        return None
    proc = subprocess.run(["git", "diff", "--name-only", "--no-renames", base, head],
                          capture_output=True, text=True, timeout=120, check=False)
    if proc.returncode != 0:
        print(f"ci_paths: git diff failed, running everything: {proc.stderr.strip()}",
              file=sys.stderr)
        return None
    return proc.stdout.splitlines() or None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ci_paths", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--base", help="base revision; empty or all zeros runs everything")
    mode.add_argument("--checks", choices=sorted(JOB_CHECKS), help="print a job's check list")
    parser.add_argument("--head", default="HEAD")
    args = parser.parse_args(argv)
    if args.checks:
        print(",".join(JOB_CHECKS[args.checks]))
        return 0
    for job, run in selected_jobs(changed_paths(args.base, args.head)).items():
        print(f"{job.replace('-', '_')}={str(run).lower()}")
    print(f"python_test_slices={json.dumps(python_test_slices.slice_numbers())}")
    print(f"python_test_slice_count={python_test_slices.SLICE_COUNT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
