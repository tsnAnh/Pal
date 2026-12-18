"""scripts/ci/check_swift_chat_scroll_writer.py: ChatListScrollView.apply is the only chat scroll writer."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "ci" / "check_swift_chat_scroll_writer.py"
sys.path.insert(0, str(SCRIPT.parent))

import check_swift_chat_scroll_writer as writer

LIST = "App/Chat/ChatTranscriptList.swift"
SURFACE = "App/Chat/ChatListSurface.swift"
COORDINATOR = "App/Chat/ChatListCoordinator.swift"
PLATFORM = "App/Platform/ChatPlatform.swift"
FIX = writer.FIX

COMPLIANT_LIST = (
    "struct ChatTranscriptList: View {\n"
    "    var body: some View {\n"
    "        ChatListView(control: scroll, source: source)\n"
    "    }\n"
    "}\n"
)
COMPLIANT_SURFACE = (
    "final class ChatListScrollView: NSScrollView {\n"
    "    var presentedOffset: Double { Double(contentOffset.y) }\n"
    "    override func scroll(_ clipView: NSClipView, to point: NSPoint) {\n"
    "        super.scroll(clipView, to: point)\n"
    "    }\n"
    "    func apply(documentHeight: Double, insets: ChatListInsets, offset: Double?) {\n"
    "        contentOffset = CGPoint(x: 0, y: offset)\n"
    "        contentView.scroll(to: CGPoint(x: 0, y: offset))\n"
    "        reflectScrolledClipView(contentView)\n"
    "    }\n"
    "}\n"
)
COMPLIANT_COORDINATOR = (
    "final class ChatListCoordinator {\n"
    "    func layoutPass() {\n"
    "        surface.apply(documentHeight: layout.documentHeight, insets: insets, offset: layout.offset)\n"
    "    }\n"
    "}\n"
)
COMPLIANT_PLATFORM = "extension View {\n    func chatRow() -> some View { self }\n}\n"


def _write(root: Path, files: dict[str, str]) -> Path:
    for name, body in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")
    return root


def _tree(tmp_path: Path, **overrides: str) -> Path:
    files = {LIST: COMPLIANT_LIST, SURFACE: COMPLIANT_SURFACE, COORDINATOR: COMPLIANT_COORDINATOR, PLATFORM: COMPLIANT_PLATFORM}
    files.update({name.replace("__", "/").replace("_swift", ".swift"): body for name, body in overrides.items()})
    return _write(tmp_path, files)


def _scan(root: Path, allowlist: str | None = None) -> list[str]:
    path = root / "allowlist.txt"
    path.write_text(allowlist or "", encoding="utf-8")
    return writer.scan(root, path)


def test_a_compliant_tree_passes(tmp_path):
    assert _scan(_tree(tmp_path)) == []


def test_the_old_flipped_list_fails_on_each_old_writer(tmp_path):
    flipped = "extension View {\n    func chatList() -> some View {\n        scaleEffect(x: 1, y: -1, anchor: .center)\n    }\n}\n"
    inset = COMPLIANT_LIST.replace("ChatListView(control: scroll, source: source)", "ScrollView { rows }.contentMargins(.top, 8, for: .automatic)")
    root = _tree(tmp_path, App__Platform__ChatPlatform_swift=flipped, App__Chat__ChatTranscriptList_swift=inset)
    text = "\n".join(_scan(root))
    assert f"{PLATFORM}:" in text and "flipped list" in text
    assert f"{LIST}:" in text and ".contentMargins" in text


@pytest.mark.parametrize(
    "call",
    [
        "proxy.scrollTo(id)",
        "let p: ScrollViewProxy",
        "ScrollViewReader { proxy in }",
        "view.setContentOffset(.zero, animated: false)",
        "scrollView.contentOffset = .zero",
        "view.scroll(to: .zero)",
        "clip.scroll(clip, to: .zero)",
        "view.scrollToVisible(rect)",
        "clip.reflectScrolledClipView(clip)",
    ],
)
def test_every_forbidden_writer_outside_apply_fails(tmp_path, call):
    surface = COMPLIANT_SURFACE.replace("Double(contentOffset.y)", "0") + f"extension ChatListScrollView {{\n    func later() {{ {call} }}\n}}\n"
    found = _scan(_tree(tmp_path, App__Chat__ChatListSurface_swift=surface))
    assert len(found) == 1 and found[0].endswith(FIX), call


def test_apply_and_the_clip_view_gate_may_write(tmp_path):
    assert "super.scroll(clipView, to: point)" in COMPLIANT_SURFACE
    assert _scan(_tree(tmp_path)) == []


def test_writers_in_other_chat_files_fail(tmp_path):
    root = _tree(tmp_path, App__Chat__ChatView_swift="func f() { proxy.scrollTo(id) }\n", App__ChatView_swift="func g() { position.scrollTo(edge: .top) }\n")
    found = _scan(root)
    assert sorted(entry.split(":")[0] for entry in found) == ["App/Chat/ChatView.swift", "App/ChatView.swift"]


def test_swiftui_scroll_state_fails_in_the_transcript_files(tmp_path):
    for index, state in enumerate((".scrollPosition($p)", "ScrollPosition(edge: .bottom)", ".defaultScrollAnchor(.bottom)")):
        listing = COMPLIANT_LIST.replace("ChatListView(control: scroll, source: source)", f"ChatListView(control: scroll, source: source){state}")
        found = _scan(_tree(tmp_path / f"list-{index}", App__Chat__ChatTranscriptList_swift=listing))
        assert len(found) == 1 and found[0].startswith(f"{LIST}:3:") and "second writer" in found[0], state
        beside = _tree(tmp_path / f"control-{index}", App__Chat__ChatListControl_swift=f"let x = {state}\n")
        assert any("ChatListControl.swift" in entry for entry in _scan(beside)), state


def test_only_the_coordinator_reads_layout_offset_and_calls_apply(tmp_path):
    reader = "final class ChatListControl {\n    var y: Double { coordinator.layout.offset }\n}\n"
    found = _scan(_tree(tmp_path / "read", App__Chat__ChatListControl_swift=reader))
    assert len(found) == 1 and "layout.offset outside ChatListCoordinator.swift" in found[0]
    caller = "final class Rival {\n    func go() { surface.apply(documentHeight: 0, insets: .zero, offset: nil) }\n}\n"
    found = _scan(_tree(tmp_path / "call", App__Chat__ChatRival_swift=caller))
    assert len(found) == 1 and "apply(documentHeight:) outside ChatListCoordinator.swift" in found[0]


def test_the_surface_must_keep_apply_and_the_coordinator_must_read_the_offset(tmp_path):
    found = _scan(_tree(tmp_path / "a", App__Chat__ChatListSurface_swift="final class ChatListScrollView {}\n"))
    assert len(found) == 1 and "no apply(documentHeight:insets:offset:)" in found[0]
    found = _scan(_tree(tmp_path / "b", App__Chat__ChatListCoordinator_swift="final class ChatListCoordinator {}\n"))
    assert len(found) == 1 and "no longer reads layout.offset" in found[0]


def test_content_offset_reads_are_only_for_the_surface(tmp_path):
    reader = "let y = geometry.contentOffset.y\n"
    found = _scan(_tree(tmp_path, App__Chat__ChatRows_swift=reader))
    assert len(found) == 1 and found[0].startswith("App/Chat/ChatRows.swift:1:") and "contentOffset" in found[0]


def test_the_transcript_loop_over_the_whole_model_fails(tmp_path):
    whole = COMPLIANT_LIST.replace("ChatListView(control: scroll, source: source)", "List { ForEach(model.rows) { Text($0.id) } }")
    found = _scan(_tree(tmp_path, App__Chat__ChatTranscriptList_swift=whole))
    assert len(found) == 1 and "model.rows" in found[0] and "ChatListView" in found[0]


def test_the_flip_and_the_mirrored_inset_fail_everywhere(tmp_path):
    root = _tree(
        tmp_path,
        App__Chat__ChatRows_swift="view.contentMargins(.top, 4, for: .automatic)\n",
        App__Platform__ChatPlatform_swift="func flip() { scaleEffect(x: 1, y: -1, anchor: .center) }\n",
    )
    found = _scan(root)
    assert len(found) == 2
    assert any(".contentMargins" in entry for entry in found) and any("flipped list" in entry for entry in found)


def test_comments_and_strings_do_not_trip_the_rule(tmp_path):
    body = '// proxy.scrollTo(id)\nlet s = "scrollTo( contentOffset"\n'
    assert _scan(_tree(tmp_path, App__Chat__ChatRows_swift=body)) == []


def test_the_per_line_opt_out_does_not_apply(tmp_path):
    body = "func f() { proxy.scrollTo(id) } // chat-scroll: ok\n"
    assert len(_scan(_tree(tmp_path, App__Chat__ChatRows_swift=body))) == 1


def test_an_allowlist_entry_waives_its_needle_in_its_file_only(tmp_path):
    root = _tree(tmp_path, App__Chat__Suggest_swift="ScrollViewReader { proxy in proxy.scrollTo(id) }\n", App__Chat__Other_swift="proxy.scrollTo(id)\n")
    entry = "App/Chat/Suggest.swift:ScrollViewReader -- the suggestion list is not the transcript\n"
    found = _scan(root, entry)
    assert [e.split(":")[0] for e in found] == ["App/Chat/Other.swift"]


def test_an_allowlist_entry_without_a_reason_is_a_parse_error(tmp_path):
    root = _tree(tmp_path)
    for entry in ("App/Chat/Suggest.swift:ScrollViewReader\n", "App/Chat/Suggest.swift:ScrollViewReader -- \n", "nocolon -- reason\n"):
        found = _scan(root, entry)
        assert len(found) == 1 and "allowlist.txt:1:" in found[0], entry


def test_an_allowlist_entry_that_matches_nothing_fails(tmp_path):
    found = _scan(_tree(tmp_path), "App/Chat/Gone.swift:scrollTo( -- list removed\n")
    assert len(found) == 1 and "matches nothing" in found[0]


def test_comments_and_blank_lines_in_the_allowlist_are_ignored(tmp_path):
    assert _scan(_tree(tmp_path), "# header\n\n") == []


def test_the_shipped_allowlist_parses_with_reasons():
    waivers, errors = writer.parse_allowlist(writer.ALLOWLIST)
    assert errors == [] and all(w.reason for w in waivers)


def test_the_cli_exits_1_and_names_the_fix_on_a_failing_tree(tmp_path):
    root = _tree(tmp_path, App__Chat__ChatRows_swift="proxy.scrollTo(id)\n")
    run = subprocess.run([sys.executable, str(SCRIPT), str(root)], capture_output=True, text=True, check=False)
    assert run.returncode == 1 and FIX in run.stdout


def test_a_tree_without_the_chat_code_has_nothing_to_judge(tmp_path):
    assert writer.main(["check", str(tmp_path)]) == 0


def test_the_real_tree_is_clean():
    assert writer.scan(REPO / "apps" / "apple") == []
