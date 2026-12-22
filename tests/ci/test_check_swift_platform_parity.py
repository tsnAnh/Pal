"""scripts/ci/check_swift_platform_parity.py: a feature on one platform only needs a recorded reason."""

from __future__ import annotations

import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "ci" / "check_swift_platform_parity.py"
sys.path.insert(0, str(SCRIPT.parent))

import check_swift_platform_parity as cpp

SHARED = (
    "import SwiftUI\n"
    "struct ProfileView: View {\n"
    "    var body: some View {\n"
    "        Button(\"Share\") {}\n"
    "    }\n"
    "}\n"
)
GATED = (
    "import SwiftUI\n"
    "struct ChatBar: View {\n"
    "    var body: some View {\n"
    "        content\n"
    "        #if os(macOS)\n"
    "        .contextMenu { Button(\"Save\") {} }\n"
    "        #endif\n"
    "    }\n"
    "}\n"
)
CHROME = (
    "import SwiftUI\n"
    "struct ChatBar: View {\n"
    "    var body: some View {\n"
    "        content\n"
    "        #if os(macOS)\n"
    "        .frame(minWidth: 480)\n"
    "        #else\n"
    "        .navigationBarTitleDisplayMode(.inline)\n"
    "        #endif\n"
    "    }\n"
    "}\n"
)
MAC_VIEW = (
    "#if os(macOS)\n"
    "import SwiftUI\n"
    "struct MacInspector: View {\n"
    "    var body: some View {\n"
    "        Button(\"Reveal\") {}\n"
    "    }\n"
    "}\n"
    "#endif\n"
)
PHONE_VIEW = MAC_VIEW.replace("os(macOS)", "os(iOS)").replace("MacInspector", "PhoneCover")
ROUTES = (
    "extension Root {\n"
    "    @ViewBuilder\n"
    "    func destination(_ route: Route) -> some View {\n"
    "        switch route {\n"
    "        case .chat(let name): Text(name)\n"
    "        case .kanban:\n"
    "            EmptyView()\n"
    "        case .library, .routines: EmptyView()\n"
    "        }\n"
    "    }\n"
    "}\n"
)
EXHAUSTIVE = {"file": "App/Root.swift", "function": "destination"}
GATE = {"file": "App/ChatBar.swift", "type": "ChatBar", "kind": "os", "why": "Finder only", "count": 1}


def _tree(tmp_path: Path, files: dict[str, str], config: dict | None = None) -> Path:
    full = {"gates": [], "pairs": [], "platformOnly": [], "exhaustive": []}
    full.update(config or {})
    (tmp_path / "App").mkdir(parents=True, exist_ok=True)
    (tmp_path / cpp.CONFIG).write_text(json.dumps(full), encoding="utf-8")
    for name, body in files.items():
        path = tmp_path / "App" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")
    return tmp_path


def _rules(found: list[str]) -> list[str]:
    return [entry.split(": ")[1] for entry in found]


def test_an_ungated_feature_passes(tmp_path):
    assert cpp.scan(_tree(tmp_path, {"Profile.swift": SHARED})) == ([], 0)


def test_a_gated_feature_without_an_entry_fails_on_the_gate_line(tmp_path):
    found, _ = cpp.scan(_tree(tmp_path, {"ChatBar.swift": GATED}))
    assert len(found) == 1 and found[0].startswith("App/ChatBar.swift:5: parity-gate:") and "ChatBar" in found[0]


def test_a_gate_without_a_feature_is_chrome_and_passes(tmp_path):
    assert cpp.scan(_tree(tmp_path, {"ChatBar.swift": CHROME})) == ([], 0)


def test_a_feature_token_in_a_comment_or_string_is_not_a_feature(tmp_path):
    body = CHROME.replace(".frame(minWidth: 480)", "// Button(\"x\") {}\n        .help(\"Button( inside text\")")
    assert cpp.scan(_tree(tmp_path, {"ChatBar.swift": body})) == ([], 0)


def test_a_matching_entry_passes_whatever_the_line_numbers(tmp_path):
    root = _tree(tmp_path, {"ChatBar.swift": "\n\n\n" + GATED}, {"gates": [GATE]})
    assert cpp.scan(root) == ([], 0)


def test_the_expression_gates_are_features_too(tmp_path):
    body = "struct Bar: View {\n    var body: some View {\n        content.macOnly { $0.contextMenu { Text(\"x\") } }\n    }\n}\n"
    found, _ = cpp.scan(_tree(tmp_path, {"Bar.swift": body}))
    assert _rules(found) == ["parity-gate"] and found[0].startswith("App/Bar.swift:3:")
    touch = "struct Bar: View {\n    var body: some View {\n        if PlatformCapabilities.hasTouchScreen {\n            Button(\"Keyboard\") {}\n        }\n    }\n}\n"
    found, _ = cpp.scan(_tree(tmp_path, {"Bar.swift": touch}))
    assert _rules(found) == ["parity-gate"] and found[0].startswith("App/Bar.swift:3:")


def test_a_second_gated_block_beyond_the_count_fails(tmp_path):
    two = GATED.replace("    }\n}\n", "        #if os(iOS)\n        .swipeActions { Button(\"Del\") {} }\n        #endif\n    }\n}\n")
    found, _ = cpp.scan(_tree(tmp_path, {"ChatBar.swift": two}, {"gates": [GATE]}))
    assert _rules(found) == ["parity-gate"] and "2 gated feature blocks" in found[0] and "allows 1" in found[0]
    assert cpp.scan(_tree(tmp_path, {"ChatBar.swift": two}, {"gates": [{**GATE, "count": 2}]})) == ([], 0)


def test_a_whole_file_mac_view_without_a_pair_fails(tmp_path):
    found, _ = cpp.scan(_tree(tmp_path, {"Mac/MacInspector.swift": MAC_VIEW}))
    assert len(found) == 1 and found[0].startswith("App/Mac/MacInspector.swift:3: parity-whole-file:") and "MacInspector" in found[0]


def test_a_whole_file_iphone_view_without_a_pair_fails(tmp_path):
    found, _ = cpp.scan(_tree(tmp_path, {"Phone/PhoneCover.swift": PHONE_VIEW}))
    assert _rules(found) == ["parity-whole-file"] and "iPhone-only view PhoneCover" in found[0]


def test_a_pair_or_platform_only_entry_covers_a_whole_file_view(tmp_path):
    pair = {"pairs": [{"mac": "MacInspector", "iphone": "ProfileView"}]}
    assert cpp.scan(_tree(tmp_path, {"Mac/MacInspector.swift": MAC_VIEW, "Profile.swift": SHARED}, pair)) == ([], 0)
    only = {"platformOnly": [{"type": "MacInspector", "kind": "os", "why": "Finder"}]}
    assert cpp.scan(_tree(tmp_path, {"Mac/MacInspector.swift": MAC_VIEW}, only)) == ([], 0)


def test_a_pair_naming_a_type_that_does_not_exist_fails(tmp_path):
    pair = {"pairs": [{"mac": "MacInspector", "iphone": "Missing"}]}
    found, _ = cpp.scan(_tree(tmp_path, {"Mac/MacInspector.swift": MAC_VIEW}, pair))
    assert _rules(found) == ["parity-whole-file"] and found[0].startswith(".platform-parity.json:") and "Missing is not declared" in found[0]


def test_a_whole_file_view_without_a_feature_passes(tmp_path):
    quiet = MAC_VIEW.replace('Button("Reveal") {}', 'Text("Reveal")')
    assert cpp.scan(_tree(tmp_path, {"Mac/MacInspector.swift": quiet})) == ([], 0)


def test_a_default_arm_in_an_exhaustive_function_fails(tmp_path):
    body = ROUTES.replace("        }\n    }\n}\n", "        default: EmptyView()\n        }\n    }\n}\n")
    config = {"exhaustive": [{**EXHAUSTIVE, "emptyArms": [{"cases": [".kanban", ".library", ".routines"], "why": "pushed"}]}]}
    found, _ = cpp.scan(_tree(tmp_path, {"Root.swift": body}, config))
    assert _rules(found) == ["parity-exhaustive"] and "default:" in found[0] and found[0].startswith("App/Root.swift:9:")


def test_an_unlisted_empty_view_arm_fails_and_a_listed_one_passes(tmp_path):
    found, _ = cpp.scan(_tree(tmp_path, {"Root.swift": ROUTES}, {"exhaustive": [EXHAUSTIVE]}))
    assert _rules(found) == ["parity-exhaustive"] * 3
    assert [entry.split(" for ")[1].split(";")[0] for entry in found] == [".kanban", ".library", ".routines"]
    listed = {"exhaustive": [{**EXHAUSTIVE, "emptyArms": [{"cases": [".kanban", ".library", ".routines"], "why": "pushed"}]}]}
    assert cpp.scan(_tree(tmp_path, {"Root.swift": ROUTES}, listed)) == ([], 0)


def test_an_exhaustive_entry_that_matches_nothing_is_stale(tmp_path):
    config = {"exhaustive": [{**EXHAUSTIVE, "function": "gone"}, {**EXHAUSTIVE, "file": "App/Nope.swift"}]}
    found, _ = cpp.scan(_tree(tmp_path, {"Root.swift": ROUTES}, config))
    assert _rules(found) == ["parity-stale", "parity-stale"]
    listed = {"emptyArms": [{"cases": [".kanban", ".library", ".routines", ".removed"], "why": "pushed"}]}
    found, _ = cpp.scan(_tree(tmp_path, {"Root.swift": ROUTES}, {"exhaustive": [{**EXHAUSTIVE, **listed}]}))
    assert _rules(found) == ["parity-stale"] and ".removed" in found[0]


def test_stale_gate_pair_and_platform_only_entries_fail(tmp_path):
    config = {
        "gates": [GATE],
        "pairs": [{"mac": "MacInspector", "iphone": "ProfileView"}],
        "platformOnly": [{"type": "ProfileView", "kind": "os", "why": "x"}],
    }
    found, _ = cpp.scan(_tree(tmp_path, {"Profile.swift": SHARED, "Mac/MacInspector.swift": MAC_VIEW.replace('Button("Reveal") {}', "Text(\"x\")")}, config))
    assert sorted(_rules(found)) == ["parity-stale"] * 3
    found, _ = cpp.scan(_tree(tmp_path, {"ChatBar.swift": GATED}, {"gates": [{**GATE, "count": 2}]}))
    assert _rules(found) == ["parity-stale"] and "allows 2" in found[0]


def test_gap_entries_warn_but_pass(tmp_path, capsys):
    pair = {"mac": "MacInspector", "iphone": "ProfileView", "kind": "gap", "why": "gap 4: no Links filter"}
    root = _tree(tmp_path, {"ChatBar.swift": GATED, "Mac/MacInspector.swift": MAC_VIEW, "Profile.swift": SHARED},
                 {"gates": [{**GATE, "kind": "gap", "why": "gap 9"}], "pairs": [pair]})
    assert cpp.scan(root) == ([], 2)
    assert cpp.main(["x", str(root)]) == 0
    assert "2 known parity gaps" in capsys.readouterr().out


def test_a_finding_fails_the_run_with_exit_one(tmp_path, capsys):
    assert cpp.main(["x", str(_tree(tmp_path, {"ChatBar.swift": GATED}))]) == 1
    assert "App/ChatBar.swift:5: parity-gate:" in capsys.readouterr().out


def test_a_missing_or_malformed_config_fails(tmp_path):
    root = _tree(tmp_path, {"Profile.swift": SHARED})
    (root / cpp.CONFIG).unlink()
    assert _rules(cpp.scan(root)[0]) == ["parity-config"]
    (root / cpp.CONFIG).write_text(json.dumps({"gates": [{**GATE, "kind": "whim"}]}), encoding="utf-8")
    found, _ = cpp.scan(root)
    assert _rules(found) == ["parity-config"] and "kind" in found[0]
    (root / cpp.CONFIG).write_text(json.dumps({"gates": [GATE, GATE]}), encoding="utf-8")
    assert "duplicate" in cpp.scan(root)[0][0]



FLAG_DEFINITIONS = (
    "enum Where {\n"
    "    static var isMac: Bool {\n"
    "        #if os(macOS)\n"
    "        true\n"
    "        #else\n"
    "        false\n"
    "        #endif\n"
    "    }\n"
    "    static var current: Kind {\n"
    "        #if os(macOS)\n"
    "        .mac\n"
    "        #else\n"
    "        .phone\n"
    "        #endif\n"
    "    }\n"
    "    static var onMac: Bool { current == .mac }\n"
    "    static let shows = PlatformVariant.pick(mac: true, iOS: false)\n"
    "    static var label: String {\n"
    "        #if os(macOS)\n"
    "        \"Mac\"\n"
    "        #else\n"
    "        \"Phone\"\n"
    "        #endif\n"
    "    }\n"
    "    static var inset: CGFloat { PlatformVariant.pick(mac: 12, iOS: 16) }\n"
    "    static var ready: Bool { cache.isWarm }\n"
    "}\n"
)
FORKED_CONSTANT = (
    "#if os(iOS)\n"
    "enum Buzz {\n"
    "    static var isSupported: Bool { UIDevice.current.userInterfaceIdiom == .phone }\n"
    "}\n"
    "#elseif os(macOS)\n"
    "enum Buzz {\n"
    "    static let isSupported = false\n"
    "}\n"
    "#endif\n"
)
BOTH_FLAG_FORKS = (
    "enum Mode {\n"
    "    #if os(macOS)\n"
    "    static let wide = true\n"
    "    #else\n"
    "    static let wide = false\n"
    "    #endif\n"
    "}\n"
)


def _flagged(tmp_path: Path, files: dict[str, str]) -> set[tuple[str, str]]:
    tree = cpp.load_tree(_tree(tmp_path, files))
    return {(f.owner, f.name) for f in tree.flags}


def _view(body: str, head: str = "struct Row: View {\n") -> str:
    return head + "    var body: some View {\n" + body + "    }\n}\n"


GAP_ONE = (
    "struct SecureFormCard: View {\n"
    "    let form: Form\n"
    "    private enum PrimaryAction {\n"
    "        case submit\n"
    "        case connect\n"
    "        case takeOver\n"
    "    }\n"
    "    private var primaryAction: PrimaryAction {\n"
    "        if form.kind == .connector { return .connect }\n"
    "        #if os(macOS)\n"
    "        if form.kind == .takeover { return .takeOver }\n"
    "        #endif\n"
    "        return .submit\n"
    "    }\n"
    "    var body: some View {\n"
    "        Text(\"x\")\n"
    "    }\n"
    "}\n"
)
FLAG_GATED = _view("        if Where.isMac, !device.mine {\n            Button(\"Remove\") {}\n        }\n")


def test_platform_flags_are_found_without_a_hand_list(tmp_path):
    flags = _flagged(tmp_path, {"Where.swift": FLAG_DEFINITIONS})
    assert flags == {("Where", "isMac"), ("Where", "current"), ("Where", "onMac"), ("Where", "shows")}


def test_a_string_a_number_or_a_plain_bool_is_not_a_platform_flag(tmp_path):
    assert ("Where", "label") not in _flagged(tmp_path, {"Where.swift": FLAG_DEFINITIONS})
    assert ("Where", "inset") not in _flagged(tmp_path, {"Where.swift": FLAG_DEFINITIONS})
    assert ("Where", "ready") not in _flagged(tmp_path, {"Where.swift": FLAG_DEFINITIONS})


def test_a_constant_forked_across_platform_arms_is_a_flag(tmp_path):
    assert _flagged(tmp_path / "a", {"Buzz.swift": FORKED_CONSTANT}) == {("Buzz", "isSupported")}
    assert _flagged(tmp_path / "b", {"Mode.swift": BOTH_FLAG_FORKS}) == {("Mode", "wide")}
    lonely = "enum Mode {\n    static let wide = true\n}\n"
    assert _flagged(tmp_path / "c", {"Mode.swift": lonely}) == set()


def test_a_feature_behind_a_platform_flag_without_an_entry_fails(tmp_path):
    found, _ = cpp.scan(_tree(tmp_path, {"Where.swift": FLAG_DEFINITIONS, "Row.swift": FLAG_GATED}))
    assert _rules(found) == ["parity-gate"] and found[0].startswith("App/Row.swift:3:") and "Where.isMac" in found[0]


def test_a_flag_gated_feature_with_an_entry_passes(tmp_path):
    gate = {"file": "App/Row.swift", "type": "Row", "kind": "chrome", "why": "iPhone removes from the detail page", "count": 1}
    root = _tree(tmp_path, {"Where.swift": FLAG_DEFINITIONS, "Row.swift": FLAG_GATED}, {"gates": [gate]})
    assert cpp.scan(root) == ([], 0)


def test_a_flag_in_a_ternary_or_switch_or_guard_gates_a_feature(tmp_path):
    ternary = _view("        Where.isMac ? Button(\"Remove\") {} : nil\n")
    switched = _view("        switch Where.current {\n        case .mac: Button(\"Remove\") {}\n        default: EmptyView()\n        }\n")
    guarded = _view("        guard Where.isMac else { return }\n        Button(\"Remove\") {}\n", "struct Row: View {\n    func make() {\n")
    for body in (ternary, switched, guarded):
        found, _ = cpp.scan(_tree(tmp_path, {"Where.swift": FLAG_DEFINITIONS, "Row.swift": body}))
        assert _rules(found) == ["parity-gate"], body


def test_a_flag_that_only_restyles_is_chrome_and_passes(tmp_path):
    chrome = _view("        Text(\"x\")\n            .padding(.horizontal, Where.isMac ? 0 : 16)\n")
    assert cpp.scan(_tree(tmp_path, {"Where.swift": FLAG_DEFINITIONS, "Row.swift": chrome})) == ([], 0)
    shown = _view("        if Where.isMac {\n            Text(\"x\").padding()\n        }\n")
    assert cpp.scan(_tree(tmp_path, {"Where.swift": FLAG_DEFINITIONS, "Row.swift": shown})) == ([], 0)


def test_a_platform_flag_that_is_not_in_the_tree_is_not_guessed(tmp_path):
    assert cpp.scan(_tree(tmp_path, {"Row.swift": FLAG_GATED})) == ([], 0)


def test_the_flag_definitions_are_not_gated_blocks(tmp_path):
    assert cpp.scan(_tree(tmp_path, {"Where.swift": FLAG_DEFINITIONS, "Mode.swift": BOTH_FLAG_FORKS})) == ([], 0)


def test_a_platform_variant_pick_of_views_gates_a_feature(tmp_path):
    picked = _view("        PlatformVariant.pick(mac: Button(\"Remove\") {}, iOS: EmptyView())\n")
    found, _ = cpp.scan(_tree(tmp_path, {"Row.swift": picked}))
    assert _rules(found) == ["parity-gate"]
    metric = _view("        Text(\"x\").frame(height: PlatformVariant.pick(mac: 30, iOS: 44))\n")
    assert cpp.scan(_tree(tmp_path, {"Row.swift": metric})) == ([], 0)


def test_the_gap_one_shape_a_platform_only_return_without_a_feature_token_fails(tmp_path):
    found, _ = cpp.scan(_tree(tmp_path, {"SecureFormCard.swift": GAP_ONE}))
    assert _rules(found) == ["parity-gate"] and found[0].startswith("App/SecureFormCard.swift:10:")
    assert "SecureFormCard" in found[0]


def test_the_gap_one_shape_with_an_entry_passes_and_without_the_gate_passes(tmp_path):
    gate = {"file": "App/SecureFormCard.swift", "type": "SecureFormCard", "kind": "gap", "why": "gap 1", "count": 1}
    assert cpp.scan(_tree(tmp_path, {"SecureFormCard.swift": GAP_ONE}, {"gates": [gate]})) == ([], 1)
    shared = GAP_ONE.replace("        #if os(macOS)\n", "").replace("        #endif\n", "")
    assert cpp.scan(_tree(tmp_path, {"SecureFormCard.swift": shared})) == ([], 0)


def test_a_platform_assignment_or_event_modifier_or_branch_in_a_view_fails(tmp_path):
    cases = {
        "assign": "        #if os(macOS)\n        selection = nil\n        #endif\n",
        "event": "        Text(\"x\")\n        #if os(macOS)\n        .onSubmit { send() }\n        #endif\n",
        "branch": "        #if os(macOS)\n        if hasTag { Text(\"tag\") }\n        #endif\n",
        "value": "        #if os(macOS)\n        true\n        #else\n        false\n        #endif\n",
    }
    for name, body in cases.items():
        found, _ = cpp.scan(_tree(tmp_path, {"Row.swift": _view(body)}))
        assert _rules(found) == ["parity-gate"], name


def test_behaviour_outside_a_view_type_or_in_a_platform_only_member_or_type_passes(tmp_path):
    model = GAP_ONE.replace("struct SecureFormCard: View", "struct SecureFormModel")
    assert cpp.scan(_tree(tmp_path, {"Model.swift": model})) == ([], 0)
    helper = _view("        Text(\"x\")\n", "struct Row: View {\n    #if os(macOS)\n    private func open() -> Int {\n        count = 1\n        return 2\n    }\n    #endif\n")
    assert cpp.scan(_tree(tmp_path, {"Row.swift": helper})) == ([], 0)
    whole_type = "#if os(macOS)\nstruct Probe: View {\n    var body: some View {\n        Text(\"x\")\n    }\n    func go() {\n        count = 1\n    }\n}\n#endif\n"
    outer = "struct Row: View {\n    var body: some View {\n        Text(\"x\")\n    }\n}\n" + whole_type
    assert cpp.scan(_tree(tmp_path, {"Row.swift": outer})) == ([], 0)


def test_pure_modifier_gates_stay_chrome_with_the_behaviour_rule(tmp_path):
    body = _view("        Text(\"x\")\n        #if os(macOS)\n        .padding(8)\n        .frame(minWidth: 480)\n        #else\n        .navigationBarTitleDisplayMode(.inline)\n        #endif\n")
    assert cpp.scan(_tree(tmp_path, {"Row.swift": body})) == ([], 0)
