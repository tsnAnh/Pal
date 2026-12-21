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

