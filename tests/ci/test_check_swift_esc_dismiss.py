"""scripts/ci/check_swift_esc_dismiss.py: a Mac popup outside the shared ESC mechanism fails wherever its Mac folder lives."""

from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "ci" / "check_swift_esc_dismiss.py"
sys.path.insert(0, str(SCRIPT.parent))

import check_swift_esc_dismiss as ced


def test_a_bare_sheet_in_a_feature_mac_folder_fails_after_app_mac_dissolves(tmp_path):
    path = tmp_path / "App/Chat/Mac/MacFind.swift"
    path.parent.mkdir(parents=True)
    path.write_text("struct MacFind: View {\n    var body: some View {\n        Text(\"x\").sheet(isPresented: $a) { Text(\"y\") }\n    }\n}\n",
                    encoding="utf-8")
    allowlist = tmp_path / "allowlist.txt"
    allowlist.write_text("", encoding="utf-8")
    found = ced.scan(tmp_path, allowlist)
    assert any(entry.startswith("App/Chat/Mac/MacFind.swift:3: esc-presentation") for entry in found), found
