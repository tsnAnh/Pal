"""scripts/ci/check_swift_platform_homes.py: whole-file platform code lives under its platform's folder."""

from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "ci" / "check_swift_platform_homes.py"
sys.path.insert(0, str(SCRIPT.parent))

import check_swift_platform_homes as cph

MAC_ONLY = "// header\nimport SwiftUI\n\n#if os(macOS)\nimport AppKit\n\nstruct MacThing: View {\n    var body: some View {\n        #if DEBUG\n        Text(\"d\")\n        #endif\n    }\n}\n#endif\n"
MIXED = "import SwiftUI\n\nstruct Thing: View {\n    var body: some View {\n        #if os(macOS)\n        Text(\"m\")\n        #else\n        Text(\"p\")\n        #endif\n    }\n}\n"
WITH_STUB = "#if os(iOS)\nstruct PhoneThing {}\n#else\nstruct PhoneThing {}\n#endif\n"


def _tree(tmp_path: Path, files: dict[str, str]) -> Path:
    for rel, body in files.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(body, encoding="utf-8")
    return tmp_path


def test_whole_file_mac_code_outside_a_mac_folder_is_reported(tmp_path):
    root = _tree(tmp_path, {"App/Chat/MacThing.swift": MAC_ONLY, "App/Chat/Mac/MacOther.swift": MAC_ONLY,
                            "App/Chat/Thing.swift": MIXED})
    assert cph.scan(root) == ["App/Chat/MacThing.swift:1: platform-home-mac: whole-file macOS code lives under a Mac/ folder of its module"]


def test_a_file_under_phone_that_also_compiles_for_mac_is_reported_and_the_run_does_not_block(tmp_path, capsys):
    root = _tree(tmp_path, {"App/Shell/Phone/HomeView.swift": WITH_STUB})
    found = cph.scan(root)
    assert len(found) == 1 and found[0].startswith("App/Shell/Phone/HomeView.swift:1: platform-home-shared")
    assert cph.main(["check", str(root)]) == 0 and "platform-home-shared" in capsys.readouterr().out
