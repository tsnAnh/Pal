#!/usr/bin/env python3
"""Move Pal app files between App folders and modules, and keep every reference to them working.

A move map (``moves/NN-<module>.txt``) holds one move per line, relative to ``apps/apple/App``:
``Mac/MacChat.swift -> Chat/Mac/MacChat.swift``; a trailing ``/`` on both sides moves a folder. ``#`` starts a
comment. Every command is safe to rerun.

    split.py plan  moves/07-chat.txt   # closure check from the index store + path-reference report; exit 1 on a problem
    split.py apply moves/07-chat.txt   # git mv, rewrite paths, widen access with split-access, record the surface
    split.py rebase [--base origin/main]   # re-apply every map that landed on the base, for files this branch added
    split.py check                     # every committed map is fully applied (no file or reference left at an old path)

The closure check and split-access read the index stores of one iOS and one macOS build of the base tree:

    xcodebuild -project Pal.xcodeproj -scheme Pal -destination 'generic/platform=iOS Simulator' \\
      -derivedDataPath build/split-index/ios COMPILER_INDEX_STORE_ENABLE=YES CODE_SIGNING_ALLOWED=NO build
    (the same with -destination 'platform=macOS' and build/split-index/macos)

A folder constant or glob in a lint that covers an old path but not its new one is never rewritten: it is listed and
the run exits 1, so a person decides whether the lint's scope follows the file. Rerun after the edit and it passes.

Exit codes: 0 done or clean, 1 a problem to fix (listed), 2 a missing input (index store, toolchain).
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import subprocess
import sys
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from enum import Enum
from fnmatch import fnmatchcase
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
IOS = "apps/apple"
APP = "App"
APP_MODULE = "Pal"
MOVES = f"{IOS}/Scripts/split/moves"
INDEX_DESTINATIONS = {"ios": "generic/platform=iOS Simulator", "macos": "platform=macOS"}
INDEX_DIR = f"{IOS}/build/split-index"
TOOL = f"{IOS}/Tools/split-access"
SURFACE = f"{IOS}/.package-surface.json"
LINT_DIR = "scripts/ci/"
SWIFTLINT_BASELINE = f"{IOS}/.swiftlint-baseline.json"
FIXPOINT_ROUNDS = 5
REFERENCE_PATHSPECS = (
    "scripts/ci/*.py", "scripts/ci/*.txt", "scripts/ci/*.json",
    f"{IOS}/.glass-lint-baseline.json", f"{IOS}/.perf-lint-baseline.json", f"{IOS}/.perf-lint-allowlist.json",
    SWIFTLINT_BASELINE, ".github/workflows/*.yml", ":(glob)**/AGENTS.md", ".agents/skills/",
    f"{IOS}/Tools/", "website/docs/",
)
TOKEN = re.compile(r"(?<![\w/.-])(?:apps/apple/)?App(?:/[\w+.*-]+)*/?(?![\w])")
SURFACE_DECL = re.compile(
    r"^\s*(?:@[\w.]+(?:\([^)]*\))?\s+)*package\s+(?:(?:static|final|override|nonisolated|mutating|convenience|"
    r"required|lazy|weak|unowned|indirect)\s+)*(?:func|var|let|init|struct|class|enum|actor|protocol|typealias|"
    r"subscript|case)\b", re.MULTILINE)

sys.path.insert(0, str(REPO / "scripts" / "ci"))

from check_swift_paths_resolve import script_paths


class SplitError(Exception):
    pass


class State(Enum):
    PENDING = "pending"
    DONE = "done"
    MISSING = "missing"
    CONFLICT = "conflict"


@dataclass(frozen=True)
class Move:
    old: str
    new: str
    is_dir: bool
    line: int


@dataclass(frozen=True)
class FileMove:
    old: str
    new: str
    state: State


@dataclass(frozen=True)
class Rewrite:
    where: str
    line: int
    old: str
    new: str


@dataclass(frozen=True)
class Refusal:
    where: str
    line: int
    token: str
    old: str
    new: str


@dataclass(frozen=True)
class Module:
    name: str
    path: str
    deps: frozenset[str]


@dataclass(frozen=True)
class Layout:
    repo: Path

    @property
    def ios(self) -> Path:
        return self.repo / IOS

    def git(self, *args: str) -> str:
        proc = subprocess.run(["git", *args], cwd=self.repo, capture_output=True, text=True, encoding="utf-8",
                              stdin=subprocess.DEVNULL, timeout=300, check=False)
        if proc.returncode != 0:
            raise SplitError(f"git {' '.join(args)}: {proc.stderr.strip()}")
        return proc.stdout

    def tracked(self, *pathspecs: str) -> list[str]:
        return sorted(self.git("ls-files", "-z", "--", *pathspecs).split("\0")[:-1])


def _clean(path: str, line: int) -> str:
    parts = path.strip().strip("/").split("/")
    if not path.strip() or path.strip().startswith("/") or any(part in ("", ".", "..") for part in parts):
        raise SplitError(f"line {line}: `{path}` must be a path relative to App/")
    return "/".join(parts)


def parse_map(text: str) -> list[Move]:
    moves: list[Move] = []
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        old, arrow, new = line.partition("->")
        if not arrow:
            raise SplitError(f"line {number}: expected `old -> new`, got `{raw.strip()}`")
        if old.strip().endswith("/") != new.strip().endswith("/"):
            raise SplitError(f"line {number}: a folder move ends both sides with `/`")
        moves.append(Move(_clean(old, number), _clean(new, number), new.strip().endswith("/"), number))
    sources = Counter(m.old for m in moves)
    targets = Counter(m.new for m in moves)
    clash = sorted({p for p, n in sources.items() if n > 1} | {p for p, n in targets.items() if n > 1})
    if clash:
        raise SplitError(f"paths named by more than one move: {', '.join(clash)}")
    return moves


def _app(rel: str) -> str:
    return f"{APP}/{rel}"


def _file_state(layout: Layout, old: str, new: str) -> State:
    old_there, new_there = (layout.ios / old).is_file(), (layout.ios / new).is_file()
    if old_there and new_there:
        return State.CONFLICT
    if old_there:
        return State.PENDING
    return State.DONE if new_there else State.MISSING


def _folder_files(layout: Layout, folder: str) -> list[str]:
    prefix = f"{IOS}/{folder}/"
    return [path[len(IOS) + 1:] for path in layout.tracked(prefix)]


def expand(layout: Layout, moves: Iterable[Move]) -> list[FileMove]:
    found: list[FileMove] = []
    for move in moves:
        old, new = _app(move.old), _app(move.new)
        if not move.is_dir:
            found.append(FileMove(old, new, _file_state(layout, old, new)))
            continue
        pending = _folder_files(layout, old)
        for path in pending:
            target = new + path[len(old):]
            found.append(FileMove(path, target, _file_state(layout, path, target)))
        if not pending:
            moved = _folder_files(layout, new)
            found.extend(FileMove(old + p[len(new):], p, State.DONE) for p in moved)
            if not moved:
                found.append(FileMove(old, new, State.MISSING))
    return found


def load_map(path: Path) -> list[Move]:
    try:
        return parse_map(path.read_text(encoding="utf-8"))
    except SplitError as exc:
        raise SplitError(f"{path}: {exc}") from exc


def landed_maps(layout: Layout, base: str | None = None) -> list[Path]:
    if base is None:
        return sorted((layout.repo / MOVES).glob("*.txt"))
    merge_base = layout.git("merge-base", base, "HEAD").strip()
    names = layout.git("ls-tree", "-r", "--name-only", merge_base, "--", MOVES).split()
    return [layout.repo / name for name in sorted(names) if name.endswith(".txt")]


def _reference_files(layout: Layout) -> list[str]:
    return layout.tracked(*REFERENCE_PATHSPECS)


def _read(layout: Layout, rel: str) -> str | None:
    try:
        return (layout.repo / rel).read_text(encoding="utf-8")
    except (UnicodeDecodeError, FileNotFoundError):
        return None


def _reference(old: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![\w/.-])((?:apps/apple/)?){re.escape(old)}(?![\w+/-]|\.\w)")


def _line_of(text: str, index: int) -> int:
    return text.count("\n", 0, index) + 1


def _baseline_rewrites(text: str, moves: dict[str, str]) -> tuple[str, list[Rewrite]]:
    data = json.loads(text)
    if json.dumps(data, separators=(",", ":"), ensure_ascii=True) != text:
        raise SplitError(f"{SWIFTLINT_BASELINE} is not in SwiftLint's compact JSON form, so it is not rewritten")
    rewrites = []
    for entry in data:
        location = entry["violation"]["location"]
        if location.get("file") in moves:
            rewrites.append(Rewrite(SWIFTLINT_BASELINE, 1, location["file"], moves[location["file"]]))
            location["file"] = moves[location["file"]]
    return json.dumps(data, separators=(",", ":"), ensure_ascii=True), rewrites


def _text_rewrites(where: str, text: str, moves: dict[str, str]) -> tuple[str, list[Rewrite]]:
    rewrites = []
    for old, new in moves.items():
        pattern = _reference(old)
        rewrites.extend(Rewrite(where, _line_of(text, m.start()), old, new) for m in pattern.finditer(text))
        text = pattern.sub(lambda m, new=new: m.group(1) + new, text)
    return text, rewrites


def rewrite_references(layout: Layout, moves: dict[str, str], write: bool) -> list[Rewrite]:
    found: list[Rewrite] = []
    for rel in _reference_files(layout):
        text = _read(layout, rel)
        if text is None:
            continue
        rewrite = _baseline_rewrites if rel == SWIFTLINT_BASELINE else (
            lambda t, m, rel=rel: _text_rewrites(rel, t, m))
        updated, rewrites = rewrite(text, moves)
        found.extend(rewrites)
        if write and updated != text:
            (layout.repo / rel).write_text(updated, encoding="utf-8")
    return found


def _covers(token: str, path: str) -> bool:
    token = token.rstrip("/")
    if "*" in token:
        return fnmatchcase(path, token)
    return path.startswith(token + "/")


@dataclass(frozen=True)
class Token:
    group: int
    line: int
    path: str
    structured: bool


def _statement_starts(tree: ast.Module | None, lines: int) -> list[int]:
    starts = list(range(lines + 2))
    for statement in tree.body if tree else []:
        for line in range(statement.lineno, (statement.end_lineno or statement.lineno) + 1):
            starts[line] = statement.lineno
    return starts


def _tokens(layout: Layout, rel: str, text: str) -> list[Token]:
    tree = None
    if rel.endswith(".py"):
        try:
            tree = ast.parse(text)
        except SyntaxError:
            tree = None
    group = _statement_starts(tree, text.count("\n") + 1)
    found = []
    for match in TOKEN.finditer(text):
        line = _line_of(text, match.start())
        found.append(Token(group[line], line, match.group(0).removeprefix(f"{IOS}/"), False))
    if tree is not None:
        found += [Token(group[line], line, path, True) for line, path, structured in script_paths(layout.ios, tree)
                  if structured]
    return [token for token in found if token.path.rstrip("/") != APP]


def _refused(tokens: list[Token], old: str, new: str) -> list[Token]:
    exact = [t for t in tokens if t.structured and t.path.rstrip("/") == old]
    covering = [t for t in tokens if _covers(t.path, old)]
    return exact + ([] if any(_covers(t.path, new) for t in tokens) else covering)


def refusals(layout: Layout, moves: dict[str, str]) -> list[Refusal]:
    found: set[Refusal] = set()
    for rel in _reference_files(layout):
        text = _read(layout, rel) if rel.startswith(LINT_DIR) else None
        if text is None:
            continue
        groups: dict[int, list[Token]] = defaultdict(list)
        for token in _tokens(layout, rel, text):
            groups[token.group].append(token)
        for tokens in groups.values():
            for old, new in moves.items():
                found.update(Refusal(rel, t.line, t.path, old, new) for t in _refused(tokens, old, new))
    return sorted(found, key=lambda r: (r.where, r.line, r.token, r.old))


def read_modules(layout: Layout) -> dict[str, Module]:
    if not (layout.ios / APP / "Package.swift").is_file():
        return {}
    proc = subprocess.run(["swift", "package", "dump-package", "--package-path", str(layout.ios / APP)],
                          capture_output=True, text=True, encoding="utf-8", timeout=600, check=False)
    if proc.returncode != 0:
        raise SplitError(f"swift package dump-package failed: {proc.stderr.strip()}")
    targets = json.loads(proc.stdout)["targets"]
    names = {t["name"] for t in targets}
    modules = {}
    for target in targets:
        if target.get("type") == "test":
            continue
        deps = set()
        for dep in target.get("dependencies", []):
            for kind in ("byName", "target"):
                if kind in dep and dep[kind][0] in names:
                    deps.add(dep[kind][0])
        path = _app(target.get("path") or f"Sources/{target['name']}")
        modules[target["name"]] = Module(target["name"], path.rstrip("/"), frozenset(deps))
    return modules


def module_of(modules: dict[str, Module], path: str) -> str:
    owners = [m for m in modules.values() if path.startswith(m.path + "/")]
    return max(owners, key=lambda m: len(m.path)).name if owners else APP_MODULE


def _tool(layout: Layout) -> Path:
    package = layout.repo / TOOL
    binary = package / ".build" / "release" / "split-access"
    sources = [p for p in (package / "Sources").rglob("*.swift")] + [package / "Package.swift"]
    if binary.is_file() and all(p.stat().st_mtime <= binary.stat().st_mtime for p in sources):
        return binary
    print(f"split: building {TOOL} (release)", file=sys.stderr)
    proc = subprocess.run(["swift", "build", "-c", "release", "--package-path", str(package)],
                          capture_output=True, text=True, encoding="utf-8", timeout=3600, check=False)
    if proc.returncode != 0:
        raise SplitError(f"building split-access failed:\n{proc.stdout[-4000:]}{proc.stderr[-4000:]}")
    return binary


def index_stores(layout: Layout, given: list[str] | None) -> list[Path]:
    stores = [Path(p) for p in given] if given else [
        layout.repo / INDEX_DIR / name / "Index.noindex" / "DataStore" for name in INDEX_DESTINATIONS]
    missing = [str(s) for s in stores if not s.is_dir()]
    if missing:
        raise SplitError("no index store at " + ", ".join(missing) + "; build both destinations first (see "
                         "`split.py --help`), or pass --index-store")
    return stores


def _run_tool(layout: Layout, args: list[str]) -> dict | list:
    proc = subprocess.run([str(_tool(layout)), *args, "--app-root", str(layout.ios)], capture_output=True,
                          text=True, encoding="utf-8", timeout=3600, check=False)
    if proc.returncode == 2:
        raise SplitError(f"split-access {args[0]}: {proc.stderr.strip()}")
    return json.loads(proc.stdout or "{}")


def _store_args(stores: list[Path]) -> list[str]:
    return [arg for store in stores for arg in ("--store", str(store))]


@dataclass(frozen=True)
class Closure:
    moved: dict[str, str]
    out_refs: dict[str, Counter[str]]
    in_refs: dict[str, set[str]]
    violations: list[str]


def closure(refs: list[dict], moves: dict[str, str], modules: dict[str, Module]) -> Closure:
    out_refs: dict[str, Counter[str]] = defaultdict(Counter)
    in_refs: dict[str, set[str]] = defaultdict(set)
    violations = set()
    for ref in refs:
        file, owner = ref["file"], ref["def_file"]
        if file in moves:
            out_refs[file][owner] += 1
        if owner in moves:
            in_refs[owner].add(file)
        user = module_of(modules, moves.get(file, file))
        home = module_of(modules, moves.get(owner, owner))
        if user == APP_MODULE or user == home or home in modules[user].deps:
            continue
        violations.add(f"{file}:{ref['line']} {ref['symbol']} -> {owner} ({user} cannot see {home})")
    return Closure(moves, out_refs, in_refs, sorted(violations))


def _report_closure(result: Closure, modules: dict[str, Module]) -> None:
    print(f"closure: {len(result.moved)} file(s), modules from "
          f"{'App/Package.swift' if modules else 'the app target only (no App/Package.swift yet)'}")
    for old, new in result.moved.items():
        before, after = module_of(modules, old), module_of(modules, new)
        outgoing = result.out_refs.get(old, Counter())
        print(f"  {old} -> {new}  [{before} -> {after}]")
        print(f"    uses {sum(outgoing.values())} reference(s) into {len(outgoing)} file(s); "
              f"used by {len(result.in_refs.get(old, ()))} file(s)")
        for owner, count in outgoing.most_common(5):
            print(f"      {count:4d}  {owner}  [{module_of(modules, result.moved.get(owner, owner))}]")
    print(f"closure violations: {len(result.violations)}")
    for line in result.violations:
        print(f"  {line}")


def _report_moves(file_moves: list[FileMove]) -> list[str]:
    counts = Counter(m.state for m in file_moves)
    print("moves: " + ", ".join(f"{counts[s]} {s.value}" for s in State if counts[s]))
    problems = []
    for move in file_moves:
        if move.state in (State.CONFLICT, State.MISSING):
            what = "both paths exist" if move.state is State.CONFLICT else "neither path exists"
            problems.append(f"{move.old} -> {move.new}: {what}")
    for line in problems:
        print(f"  {line}")
    return problems


def _report_paths(rewrites: list[Rewrite], refused: list[Refusal], verb: str) -> None:
    print(f"path references {verb}: {len(rewrites)}")
    for r in rewrites:
        print(f"  {r.where}:{r.line}: {r.old} -> {r.new}")
    print(f"folder constants and globs to decide by hand: {len(refused)}")
    for r in refused:
        print(f"  {r.where}:{r.line}: `{r.token}` covers {r.old} but not {r.new}")


def _moving(file_moves: list[FileMove]) -> dict[str, str]:
    return {m.old: m.new for m in file_moves if m.state in (State.PENDING, State.DONE)}


def plan(layout: Layout, map_path: Path, stores: list[str] | None) -> int:
    file_moves = expand(layout, load_map(map_path))
    problems = _report_moves(file_moves)
    moves = _moving(file_moves)
    modules = read_modules(layout)
    refs = _run_tool(layout, ["refs", *_store_args(index_stores(layout, stores))])
    result = closure(refs, moves, modules)
    _report_closure(result, modules)
    pending = {m.old: m.new for m in file_moves if m.state is State.PENDING}
    refused = refusals(layout, moves)
    _report_paths(rewrite_references(layout, pending, write=False), refused, "to rewrite")
    return 1 if problems or result.violations or refused else 0


def _build_logs(layout: Layout) -> tuple[bool, list[Path]]:
    subprocess.run(["xcodegen", "generate"], cwd=layout.ios, capture_output=True, timeout=600, check=True)
    logs, ok = [], True
    for name, destination in INDEX_DESTINATIONS.items():
        log = layout.repo / INDEX_DIR / f"{name}.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("w", encoding="utf-8") as out:
            proc = subprocess.run(["xcodebuild", "-project", "Pal.xcodeproj", "-scheme", "Pal", "-destination",
                                   destination, "-derivedDataPath", str(layout.repo / INDEX_DIR / name),
                                   "COMPILER_INDEX_STORE_ENABLE=YES", "CODE_SIGNING_ALLOWED=NO", "build"],
                                  cwd=layout.ios, stdout=out, stderr=subprocess.STDOUT, timeout=7200, check=False)
        ok = ok and proc.returncode == 0
        logs.append(log)
    return ok, logs


def _widen(layout: Layout, modules: dict[str, Module], moves: dict[str, str], stores: list[Path]) -> list[str]:
    files = [p[len(IOS) + 1:] for p in layout.tracked(f"{IOS}/{APP}/*.swift")]
    assignment = {path: module_of(modules, path) for path in files if module_of(modules, path) != APP_MODULE}
    scratch = layout.repo / INDEX_DIR
    scratch.mkdir(parents=True, exist_ok=True)
    (scratch / "modules.json").write_text(json.dumps({"app_module": APP_MODULE, "modules": assignment}), encoding="utf-8")
    (scratch / "renames.json").write_text(json.dumps(moves), encoding="utf-8")
    summary = _run_tool(layout, ["widen", *_store_args(stores), "--modules", str(scratch / "modules.json"),
                                 "--renames", str(scratch / "renames.json")])
    problems = list(summary.get("problems", []))
    for _ in range(FIXPOINT_ROUNDS):
        built, logs = _build_logs(layout)
        if built:
            return problems
        args = [arg for log in logs for arg in ("--log", str(log))]
        if not _run_tool(layout, ["widen-errors", *args]).get("widened"):
            return [*problems, f"both builds still fail after widening; see {', '.join(map(str, logs))}"]
    return [*problems, f"no clean build after {FIXPOINT_ROUNDS} widening rounds"]


def record_surface(layout: Layout, modules: dict[str, Module]) -> None:
    counts: Counter[str] = Counter()
    for path in layout.tracked(f"{IOS}/{APP}/*.swift"):
        module = module_of(modules, path[len(IOS) + 1:])
        if module != APP_MODULE:
            counts[module] += len(SURFACE_DECL.findall((layout.repo / path).read_text(encoding="utf-8")))
    (layout.repo / SURFACE).write_text(json.dumps(dict(sorted(counts.items())), indent=2) + "\n", encoding="utf-8")


def apply(layout: Layout, map_path: Path, stores: list[str] | None, tolerate_missing: bool = False) -> int:
    file_moves = expand(layout, load_map(map_path))
    if tolerate_missing:
        file_moves = [m for m in file_moves if m.state is not State.MISSING]
    if _report_moves(file_moves):
        return 1
    moves = _moving(file_moves)
    modules = read_modules(layout)
    index = index_stores(layout, stores) if modules else []
    if modules:
        result = closure(_run_tool(layout, ["refs", *_store_args(index)]), moves, modules)
        if result.violations:
            _report_closure(result, modules)
            return 1
    for move in (m for m in file_moves if m.state is State.PENDING):
        (layout.repo / IOS / move.new).parent.mkdir(parents=True, exist_ok=True)
        layout.git("mv", f"{IOS}/{move.old}", f"{IOS}/{move.new}")
    rewrites = rewrite_references(layout, moves, write=True)
    problems = _widen(layout, modules, moves, index) if modules else []
    if modules:
        record_surface(layout, modules)
    refused = refusals(layout, moves)
    _report_paths(rewrites, refused, "rewritten")
    for line in problems:
        print(f"  split-access: {line}")
    return 1 if refused or problems else 0


def _checked_text(layout: Layout, rel: str) -> str:
    text = _read(layout, rel) or ""
    if rel != SWIFTLINT_BASELINE or not text:
        return text
    return "\n".join(entry["violation"]["location"].get("file", "") for entry in json.loads(text))


def check(layout: Layout) -> int:
    leftovers = []
    references = {rel: _checked_text(layout, rel) for rel in _reference_files(layout)}
    for map_path in landed_maps(layout):
        for move in load_map(map_path):
            old = _app(move.old)
            left = _folder_files(layout, old) if move.is_dir else ([old] if (layout.ios / old).is_file() else [])
            leftovers += [f"{map_path.name}:{move.line}: {path} is still at its old path" for path in left]
            pattern = re.compile(rf"(?<![\w/.-])(?:apps/apple/)?{re.escape(old)}/[\w+./-]+") if move.is_dir else _reference(old)
            for rel, text in references.items():
                leftovers += [f"{rel}:{_line_of(text, m.start())}: still names {m.group(0)} ({map_path.name})"
                              for m in pattern.finditer(text)]
    for line in leftovers:
        print(line)
    if leftovers:
        print(f"\n{len(leftovers)} leftover(s) of landed move maps; run `python3 {IOS}/Scripts/split/split.py rebase`")
    return 1 if leftovers else 0


def rebase(layout: Layout, base: str, stores: list[str] | None) -> int:
    status = 0
    for map_path in landed_maps(layout, base):
        print(f"== {map_path.name}")
        status = max(status, apply(layout, map_path, stores, tolerate_missing=True))
    return status


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="split.py", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--repo", type=Path, default=REPO, help="repository root (default: this checkout)")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("plan", "apply"):
        command = commands.add_parser(name)
        command.add_argument("map", type=Path)
        command.add_argument("--index-store", action="append", help="an Index.noindex/DataStore; repeat per destination")
    rebase_parser = commands.add_parser("rebase")
    rebase_parser.add_argument("--base", default="origin/main")
    rebase_parser.add_argument("--index-store", action="append")
    commands.add_parser("check")
    args = parser.parse_args(argv)
    layout = Layout(args.repo.resolve())
    actions = {
        "plan": lambda: plan(layout, args.map, args.index_store),
        "apply": lambda: apply(layout, args.map, args.index_store),
        "rebase": lambda: rebase(layout, args.base, args.index_store),
        "check": lambda: check(layout),
    }
    try:
        return actions[args.command]()
    except SplitError as exc:
        print(f"split: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
