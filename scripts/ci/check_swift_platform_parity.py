#!/usr/bin/env python3
"""Fail when a Pal feature exists on one platform only without a recorded reason.

Pal is one SwiftUI target for iPhone and Mac, and every surface and feature must be the same on both. A feature that
only one platform has is allowed when ``.platform-parity.json`` (next to ``project.yml``) says why; the reason lives
in that file, never in a Swift comment. Config entries that match nothing fail, so the file only shrinks as gaps close.

Rules (each finding is ``path:line: rule-id: message``):

* parity-gate: a platform gate in ``App/`` (``#if os(iOS)``, ``#if os(macOS)``, ``!os(...)``, ``canImport(UIKit)``,
  ``canImport(AppKit)`` with their ``#elseif``/``#else`` arms, ``.macOnly {``, ``.iOSOnly {``,
  ``PlatformCapabilities.hasTouchScreen``, ``userInterfaceIdiom``) wraps a feature token (``Button``, ``Toggle``,
  ``Menu``, ``NavigationLink``, ``.contextMenu``, ``.swipeActions``, ``.sheet``, ``.fullCover``, ``.macSheet``,
  ``.macConfirm``, ``.macAlert``, ``.keyboardShortcut``, ``ToolbarItem``, ``.onDrop``, ``.draggable``,
  ``.onKeyPress``) and has no ``gates`` entry ``{file, type, kind, why, count}``, or more gated feature blocks exist
  in that file and top-level type than ``count``. Matching ignores line numbers. Whole-file platform files belong to
  parity-whole-file. A gate with no feature token is chrome and passes.
* parity-whole-file: a whole-file platform file (the detection of ``check_swift_platform_homes``) declares a SwiftUI
  ``View``, ``ViewModifier``, ``Commands`` or ``Scene`` that contains a feature token and is in neither ``pairs``
  (``{mac, iphone}``, both types must exist in the tree) nor ``platformOnly`` (``{type, kind, why}``), or a pair names
  a type that is not declared.
* parity-exhaustive: inside each ``exhaustive`` function ``{file, function, emptyArms}`` a ``default:`` fails, and so
  does a ``case`` that renders ``EmptyView()`` unless ``emptyArms`` lists the case with a why.
* parity-stale: a config entry that matches nothing, a count above what the code has, or an ``emptyArms`` case that
  no longer renders ``EmptyView()``.
* parity-config: the config file is missing or malformed.

``kind`` is ``hardware``, ``os`` or ``chrome`` for a reason the platform forces, and ``gap`` for a known deficiency
(allowed on ``gates`` and ``pairs``). Gaps print one warning line and never block. Exit code 1 on any finding.

Run: python scripts/ci/check_swift_platform_parity.py [apps_apple_root]
"""

from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parent))

import swift_source as ss
from check_swift_platform_homes import Platform, whole_file_platform
from swift_files import swift_files

CONFIG = ".platform-parity.json"
GAP = "gap"
GATE_KINDS = frozenset({"hardware", "os", "chrome", GAP})
ONLY_KINDS = frozenset({"hardware", "os"})
FEATURE = re.compile(
    r"\b(?:Button|Toggle|Menu|NavigationLink)\s*[({]|\bToolbarItem"
    r"|\.(?:contextMenu|swipeActions|sheet|fullCover|macSheet|macConfirm|macAlert|keyboardShortcut|onDrop|draggable|onKeyPress)\s*[({]"
)
DIRECTIVE = re.compile(r"^[ \t]*#(if|elseif|else|endif)\b(.*)$", re.MULTILINE)
PLATFORM_CONDITION = re.compile(r"\bos\((?:iOS|macOS)\)|\bcanImport\((?:UIKit|AppKit)\)")
BLOCK_GATE = re.compile(r"\b(?:macOnly|iOSOnly)\s*\{")
EXPRESSION_GATE = re.compile(r"PlatformCapabilities\.hasTouchScreen|\buserInterfaceIdiom\b")
ELSE_CHAIN = re.compile(r"\s*else\b")
ARM_EVENT = re.compile(r"[{}]|^[ \t]*(?:@unknown\s+)?(?:case\b|default\s*:)", re.MULTILINE)
DEFAULT_ARM = re.compile(r"^[ \t]*(?:@unknown\s+)?default\s*:", re.MULTILINE)
SOURCE_BASES = ("App", "Packages")
NO_TYPE = "(file scope)"


class Finding(NamedTuple):
    path: str
    line: int
    rule: str
    message: str

    def __str__(self) -> str:
        return f"{self.path}:{self.line}: {self.rule}: {self.message}"


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class Gate:
    file: str
    type: str
    kind: str
    why: str
    count: int


@dataclass(frozen=True)
class Pair:
    mac: str
    iphone: str
    kind: str
    why: str


@dataclass(frozen=True)
class PlatformOnly:
    type: str
    kind: str
    why: str


@dataclass(frozen=True)
class EmptyArm:
    cases: tuple[str, ...]
    why: str


@dataclass(frozen=True)
class Exhaustive:
    file: str
    function: str
    empty_arms: tuple[EmptyArm, ...]


@dataclass(frozen=True)
class Config:
    text: str
    gates: tuple[Gate, ...]
    pairs: tuple[Pair, ...]
    platform_only: tuple[PlatformOnly, ...]
    exhaustive: tuple[Exhaustive, ...]

    def line_of(self, *needles: str) -> int:
        for needle in needles:
            for number, line in enumerate(self.text.splitlines(), 1):
                if needle in line:
                    return number
        return 1


def _entries(raw: dict, key: str) -> list[dict]:
    entries = raw.get(key, [])
    if not isinstance(entries, list) or not all(isinstance(e, dict) for e in entries):
        raise ConfigError(f"'{key}' must be a list of objects")
    return entries


def _text(entry: dict, key: str, where: str, allowed: frozenset[str] | None = None) -> str:
    value = entry.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"{where}: '{key}' must be a non-empty string")
    if allowed is not None and value not in allowed:
        raise ConfigError(f"{where}: '{key}' must be one of {', '.join(sorted(allowed))}")
    return value


def _only_keys(entry: dict, keys: set[str], where: str) -> None:
    extra = sorted(set(entry) - keys)
    if extra:
        raise ConfigError(f"{where}: unknown field {', '.join(extra)}")


def _gate(entry: dict) -> Gate:
    where = f"gates entry {entry.get('file')}:{entry.get('type')}"
    _only_keys(entry, {"file", "type", "kind", "why", "count"}, where)
    count = entry.get("count")
    if not isinstance(count, int) or isinstance(count, bool) or count < 1:
        raise ConfigError(f"{where}: 'count' must be a positive integer")
    return Gate(_text(entry, "file", where), _text(entry, "type", where), _text(entry, "kind", where, GATE_KINDS),
                _text(entry, "why", where), count)


def _pair(entry: dict) -> Pair:
    where = f"pairs entry {entry.get('mac')}/{entry.get('iphone')}"
    _only_keys(entry, {"mac", "iphone", "kind", "why"}, where)
    kind = entry.get("kind", "pair")
    if kind not in {"pair", GAP}:
        raise ConfigError(f"{where}: 'kind' must be pair or {GAP}")
    why = _text(entry, "why", where) if kind == GAP else str(entry.get("why", ""))
    return Pair(_text(entry, "mac", where), _text(entry, "iphone", where), kind, why)


def _platform_only(entry: dict) -> PlatformOnly:
    where = f"platformOnly entry {entry.get('type')}"
    _only_keys(entry, {"type", "kind", "why"}, where)
    return PlatformOnly(_text(entry, "type", where), _text(entry, "kind", where, ONLY_KINDS), _text(entry, "why", where))


def _empty_arm(entry: dict, where: str) -> EmptyArm:
    _only_keys(entry, {"cases", "why"}, where)
    cases = entry.get("cases")
    if not isinstance(cases, list) or not cases or not all(isinstance(c, str) and c.strip() for c in cases):
        raise ConfigError(f"{where}: 'cases' must be a non-empty list of case names")
    return EmptyArm(tuple(cases), _text(entry, "why", where))


def _exhaustive(entry: dict) -> Exhaustive:
    where = f"exhaustive entry {entry.get('file')}:{entry.get('function')}"
    _only_keys(entry, {"file", "function", "emptyArms"}, where)
    arms = entry.get("emptyArms", [])
    if not isinstance(arms, list) or not all(isinstance(a, dict) for a in arms):
        raise ConfigError(f"{where}: 'emptyArms' must be a list of objects")
    return Exhaustive(_text(entry, "file", where), _text(entry, "function", where),
                      tuple(_empty_arm(a, where) for a in arms))


def _unique(items: list, key, label: str) -> None:
    seen = set()
    for item in items:
        if key(item) in seen:
            raise ConfigError(f"duplicate {label} entry {key(item)}")
        seen.add(key(item))


def load_config(root: Path) -> Config:
    path = root / CONFIG
    if not path.is_file():
        raise ConfigError(f"{CONFIG} is missing; it records why a feature may exist on one platform only")
    text = path.read_text(encoding="utf-8")
    try:
        raw = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ConfigError(f"not valid JSON ({exc})") from exc
    if not isinstance(raw, dict) or set(raw) - {"gates", "pairs", "platformOnly", "exhaustive"}:
        raise ConfigError("top level must be an object with gates, pairs, platformOnly and exhaustive")
    config = Config(
        text,
        tuple(_gate(e) for e in _entries(raw, "gates")),
        tuple(_pair(e) for e in _entries(raw, "pairs")),
        tuple(_platform_only(e) for e in _entries(raw, "platformOnly")),
        tuple(_exhaustive(e) for e in _entries(raw, "exhaustive")),
    )
    _unique(list(config.gates), lambda g: (g.file, g.type), "gates")
    _unique(list(config.platform_only), lambda o: o.type, "platformOnly")
    _unique(list(config.exhaustive), lambda x: (x.file, x.function), "exhaustive")
    return config


@dataclass(frozen=True)
class Region:
    start: int
    end: int
    label: str


@dataclass(frozen=True)
class Block:
    rel: str
    line: int
    type: str
    label: str


@dataclass(frozen=True)
class Surface:
    name: str
    platform: Platform
    rel: str
    line: int
    featured: bool


@dataclass(frozen=True)
class Tree:
    sources: tuple[ss.Source, ...]
    declared: frozenset[str]
    ui_names: frozenset[str]
    decls: dict[str, list[ss.Decl]]

    def source(self, rel: str) -> ss.Source | None:
        return next((s for s in self.sources if s.rel == rel), None)


def _leaf(name: str) -> str:
    return name.rsplit(".", 1)[-1]


def load_tree(root: Path) -> Tree:
    sources = tuple(ss.load(root, p) for p in swift_files(root, *SOURCE_BASES))
    parsed = {s.rel: ss.decls(s) for s in sources}
    every = [d for found in parsed.values() for d in found]
    return Tree(
        sources,
        frozenset(_leaf(d.name) for d in every if d.keyword != "extension"),
        frozenset(_leaf(d.name) for d in every if d.keyword != "extension" and d.conforms_ui),
        parsed,
    )


def _group_regions(src: ss.Source) -> list[Region]:
    stack: list[tuple[int, list[str]]] = []
    found = []
    for match in DIRECTIVE.finditer(src.text):
        word, condition = match.group(1), match.group(2).strip()
        if word == "if":
            stack.append((match.start(), [condition]))
        elif word == "elseif" and stack:
            stack[-1][1].append(condition)
        elif word == "endif" and stack:
            start, conditions = stack.pop()
            if any(PLATFORM_CONDITION.search(c) for c in conditions):
                found.append(Region(start, match.end(), f"#if {conditions[0]}"))
    return found


def _after_else(text: str, end: int) -> int:
    while True:
        chained = ELSE_CHAIN.match(text, end)
        brace = text.find("{", chained.end()) if chained else -1
        if brace < 0:
            return end
        end = ss.close_brace(text, brace) + 1


def _expression_region(text: str, match: re.Match[str]) -> Region:
    eol = text.find("\n", match.start())
    eol = len(text) if eol < 0 else eol
    brace = text.find("{", match.start(), eol)
    if brace >= 0:
        return Region(match.start(), _after_else(text, ss.close_brace(text, brace) + 1), match.group(0))
    end = eol
    while True:
        following = re.match(r"\s*[?:]", text[end:])
        if not following:
            return Region(match.start(), end, match.group(0))
        nxt = text.find("\n", end + following.end())
        end = len(text) if nxt < 0 else nxt


def _expression_regions(src: ss.Source) -> list[Region]:
    found = [Region(m.start(), ss.close_brace(src.text, m.end() - 1) + 1, m.group(0).split()[0].rstrip("{"))
             for m in BLOCK_GATE.finditer(src.text)]
    found += [_expression_region(src.text, m) for m in EXPRESSION_GATE.finditer(src.text)]
    return found


def _innermost_region(regions: list[Region], offset: int) -> Region | None:
    inside = [r for r in regions if r.start <= offset < r.end]
    return min(inside, key=lambda r: r.end - r.start) if inside else None


def _owner_name(tops: list[ss.Decl], offset: int) -> str:
    owner = next((d for d in tops if d.contains(offset)), None)
    return _leaf(owner.name) if owner else NO_TYPE


def feature_blocks(src: ss.Source, found: list[ss.Decl]) -> list[Block]:
    regions = [*_group_regions(src), *_expression_regions(src)]
    tops = ss.top_level(found)
    gated: dict[tuple[Region, str], None] = {}
    for match in FEATURE.finditer(src.text):
        region = _innermost_region(regions, match.start())
        if region is not None:
            gated.setdefault((region, _owner_name(tops, match.start())))
    return sorted((Block(src.rel, src.line(r.start), owner, r.label) for r, owner in gated), key=lambda b: b.line)


def _gate_findings(tree: Tree, config: Config) -> tuple[list[Finding], int]:
    blocks: dict[tuple[str, str], list[Block]] = {}
    for src in tree.sources:
        if src.rel.startswith("App/") and whole_file_platform(src.raw) is None:
            for block in feature_blocks(src, tree.decls[src.rel]):
                blocks.setdefault((block.rel, block.type), []).append(block)
    allowed = {(g.file, g.type): g for g in config.gates}
    findings = []
    for key, found in blocks.items():
        entry = allowed.get(key)
        if entry is None:
            findings += [Finding(b.rel, b.line, "parity-gate", _ungated(b)) for b in found]
        elif len(found) > entry.count:
            extra = found[entry.count]
            findings.append(Finding(extra.rel, extra.line, "parity-gate", _over_count(key, len(found), entry.count)))
    findings += _stale_gates(config, blocks)
    gaps = sum(1 for g in config.gates if g.kind == GAP and (g.file, g.type) in blocks)
    return findings, gaps


def _ungated(block: Block) -> str:
    return (
        f"{block.label} hides a feature in {block.type} on one platform with no reason on record; make it shared, "
        f"or add a gates entry {{file, type, kind, why, count}} to {CONFIG}"
    )


def _over_count(key: tuple[str, str], found: int, allowed: int) -> str:
    return (
        f"{found} gated feature blocks in {key[1]} but {CONFIG} allows {allowed}; make the new one shared, "
        "or raise count with a why"
    )


def _stale_gates(config: Config, blocks: dict[tuple[str, str], list[Block]]) -> list[Finding]:
    findings = []
    for gate in config.gates:
        found = len(blocks.get((gate.file, gate.type), []))
        if found < gate.count:
            line = config.line_of(f'"type": {json.dumps(gate.type)}')
            findings.append(Finding(CONFIG, line, "parity-stale", (
                f"gates entry {gate.file} {gate.type} allows {gate.count} gated feature blocks but the code has {found}; "
                "lower count or delete the entry"
            )))
    return findings


def _surfaces(src: ss.Source, found: list[ss.Decl], ui_names: frozenset[str]) -> list[Surface]:
    platform = whole_file_platform(src.raw)
    if platform is None:
        return []
    owners = {id(d) for d in (ss.innermost(found, m.start()) for m in FEATURE.finditer(src.text)) if d}
    surfaces: dict[str, Surface] = {}
    for decl in found:
        if _is_ui(decl, ui_names):
            name = _surface_name(decl, src)
            known = surfaces.get(name)
            featured = id(decl) in owners or (known is not None and known.featured)
            surfaces[name] = Surface(name, platform, src.rel, known.line if known else src.line(decl.start), featured)
    return list(surfaces.values())


def _surface_name(decl: ss.Decl, src: ss.Source) -> str:
    name = _leaf(decl.name)
    return f"{name} in {Path(src.rel).name}" if decl.keyword == "extension" and name == "View" else name


def _is_ui(decl: ss.Decl, ui_names: frozenset[str]) -> bool:
    if decl.keyword == "protocol":
        return False
    if decl.keyword == "extension":
        return decl.conforms_ui or _leaf(decl.name) in ui_names or decl.name in ss.UI_PROTOCOLS
    return decl.conforms_ui


def _whole_file_findings(tree: Tree, config: Config) -> tuple[list[Finding], int]:
    surfaces = [s for src in tree.sources if src.rel.startswith("App/")
                for s in _surfaces(src, tree.decls[src.rel], tree.ui_names)]
    only = {o.type for o in config.platform_only}
    macs = {p.mac for p in config.pairs}
    phones = {p.iphone for p in config.pairs}
    findings = [
        Finding(s.rel, s.line, "parity-whole-file", _uncovered(s))
        for s in surfaces
        if s.featured and s.name not in only and s.name not in (macs if s.platform is Platform.MAC else phones)
    ]
    findings += _pair_findings(config, tree, surfaces)
    findings += _stale_only(config, surfaces)
    gaps = sum(1 for p in config.pairs if p.kind == GAP and _pair_used(p, surfaces))
    return findings, gaps


def _uncovered(surface: Surface) -> str:
    side = "Mac" if surface.platform is Platform.MAC else "iPhone"
    return (
        f"{side}-only view {surface.name} has a feature and no counterpart on record; add a pairs entry "
        f"{{mac, iphone}} or a platformOnly entry {{type, kind, why}} to {CONFIG}"
    )


def _pair_used(pair: Pair, surfaces: list[Surface]) -> bool:
    return any(
        s.name == (pair.mac if s.platform is Platform.MAC else pair.iphone) and (s.featured or pair.kind == GAP)
        for s in surfaces
    )


def _pair_findings(config: Config, tree: Tree, surfaces: list[Surface]) -> list[Finding]:
    findings = []
    for pair in config.pairs:
        line = config.line_of(f'"mac": {json.dumps(pair.mac)}')
        missing = [t for t in (pair.mac, pair.iphone) if t not in tree.declared]
        for name in missing:
            findings.append(Finding(CONFIG, line, "parity-whole-file", (
                f"pairs entry {pair.mac}/{pair.iphone}: {name} is not declared in the tree"
            )))
        if not missing and not _pair_used(pair, surfaces):
            findings.append(Finding(CONFIG, line, "parity-stale", (
                f"pairs entry {pair.mac}/{pair.iphone}: neither side is a whole-file platform view with a feature; delete the entry"
            )))
    return findings


def _stale_only(config: Config, surfaces: list[Surface]) -> list[Finding]:
    names = {s.name for s in surfaces if s.featured}
    return [
        Finding(CONFIG, config.line_of(f'"type": {json.dumps(o.type)}'), "parity-stale",
                f"platformOnly entry {o.type} is not a whole-file platform view with a feature; delete the entry")
        for o in config.platform_only if o.type not in names
    ]


def _case_names(label: str) -> list[str]:
    names, depth, current = [], 0, ""
    for char in label + ",":
        depth += (char == "(") - (char == ")")
        if char == "," and depth == 0:
            names.append(re.sub(r"\s+where\b.*", "", current).split("(")[0].strip())
            current = ""
        else:
            current += char
    return [n for n in names if n]


def _label_colon(text: str, start: int) -> int:
    depth = 0
    for i in range(start, len(text)):
        depth += (text[i] in "([") - (text[i] in ")]")
        if text[i] == ":" and depth == 0:
            return i
    return len(text)


def _arm_events(text: str, lo: int, hi: int) -> list[tuple[int, str, int]]:
    events, depth = [], 0
    for match in ARM_EVENT.finditer(text, lo, hi):
        token = match.group(0)
        if token == "{":
            depth += 1
            events.append((match.start(), "open", depth))
        elif token == "}":
            events.append((match.start(), "close", depth))
            depth -= 1
        else:
            events.append((match.start(), "arm", depth))
    return events


def _arms(text: str, lo: int, hi: int) -> list[tuple[int, str, str]]:
    events = _arm_events(text, lo, hi)
    arms = []
    for index, (offset, kind, depth) in enumerate(events):
        if kind != "arm":
            continue
        colon = _label_colon(text, offset)
        end = next((o for o, k, d in events[index + 1:] if k != "open" and d <= depth), hi)
        arms.append((offset, text[offset:colon].strip(), re.sub(r"\s+", "", text[colon + 1:end])))
    return arms


def _exhaustive_findings(tree: Tree, config: Config) -> list[Finding]:
    findings = []
    for entry in config.exhaustive:
        src = tree.source(entry.file)
        spans = ss.function_bodies(src, entry.function) if src else []
        if not spans:
            where = f"{entry.file} does not exist" if src is None else f"{entry.function} is not declared in {entry.file}"
            findings.append(Finding(CONFIG, config.line_of(f'"function": {json.dumps(entry.function)}'), "parity-stale",
                                    f"exhaustive entry {where}; delete the entry"))
            continue
        findings += _function_findings(src, spans, entry, config)
    return findings


def _function_findings(src: ss.Source, spans: list[tuple[int, int]], entry: Exhaustive, config: Config) -> list[Finding]:
    allowed = {case: arm.why for arm in entry.empty_arms for case in arm.cases}
    seen: set[str] = set()
    findings = []
    for lo, hi in spans:
        for match in DEFAULT_ARM.finditer(src.text, lo, hi):
            findings.append(Finding(src.rel, src.line(match.start()), "parity-exhaustive", (
                f"{entry.function} has a default: arm, so a new case compiles and renders nothing; list every case"
            )))
        for offset, label, body in _arms(src.text, lo, hi):
            if body != "EmptyView()" or not label.startswith("case"):
                continue
            for name in _case_names(label[len("case"):]):
                seen.add(name)
                if name not in allowed:
                    findings.append(Finding(src.rel, src.line(offset), "parity-exhaustive", (
                        f"{entry.function} renders EmptyView() for {name}; give it a view, or list it in emptyArms with a why"
                    )))
    for case in sorted(set(allowed) - seen):
        findings.append(Finding(CONFIG, config.line_of(json.dumps(case)), "parity-stale", (
            f"emptyArms case {case} in {entry.function} no longer renders EmptyView(); delete it"
        )))
    return findings


def scan(root: Path) -> tuple[list[str], int]:
    if not (root / "App").is_dir():
        return [], 0
    try:
        config = load_config(root)
    except ConfigError as exc:
        return [str(Finding(CONFIG, 1, "parity-config", str(exc)))], 0
    tree = load_tree(root)
    gate_findings, gate_gaps = _gate_findings(tree, config)
    file_findings, pair_gaps = _whole_file_findings(tree, config)
    findings = [*gate_findings, *file_findings, *_exhaustive_findings(tree, config)]
    return [str(f) for f in sorted(findings, key=lambda f: (f.path, f.line, f.rule))], gate_gaps + pair_gaps


def main(argv: list[str]) -> int:
    root = Path(argv[1]) if len(argv) > 1 else Path(__file__).resolve().parents[2] / "apps" / "apple"
    found, gaps = scan(root)
    for entry in found:
        print(entry)
    if gaps:
        print(f"warning: {gaps} known parity gaps (not blocking; listed with kind gap in {CONFIG})")
    if found:
        print(f"\n{len(found)} platform parity finding(s). iPhone and Mac ship the same features; record a real reason in {CONFIG} or make the feature shared.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
