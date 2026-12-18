"""scripts/ci/check_swift_chat_scroll.py: the chat list scrolls vertically only and a chat that had rows never opens empty."""

from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "ci" / "check_swift_chat_scroll.py"
sys.path.insert(0, str(SCRIPT.parent))

import check_swift_chat_scroll as css

MODEL_CACHE = "App/Chat/ChatModelCache.swift"
SURFACE = "App/Chat/ChatListSurface.swift"

COMPLIANT_SURFACE = (
    "#if os(iOS)\n"
    "final class ChatListScrollView: UIScrollView {\n"
    "    func apply(offset: Double) {\n"
    "        contentSize = CGSize(width: bounds.width, height: documentHeight)\n"
    "        contentOffset = CGPoint(x: 0, y: offset)\n"
    "    }\n"
    "}\n"
    "#else\n"
    "final class ChatListScrollView: NSScrollView {\n"
    "    init() {\n"
    "        hasHorizontalScroller = false\n"
    "    }\n"
    "    func apply(offset: Double) {\n"
    "        document.frame = CGRect(x: 0, y: 0, width: contentView.bounds.width, height: documentHeight)\n"
    "        contentView.scroll(to: CGPoint(x: 0, y: offset))\n"
    "    }\n"
    "    override func scroll(_ clipView: NSClipView, to point: NSPoint) {\n"
    "        super.scroll(clipView, to: point)\n"
    "    }\n"
    "}\n"
    "#endif\n"
)


def _surface(tmp_path: Path, body: str = COMPLIANT_SURFACE) -> Path:
    path = tmp_path / SURFACE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    return tmp_path


def test_a_vertical_only_surface_passes(tmp_path):
    assert css.scan(_surface(tmp_path)) == []


def test_an_offset_written_without_x_zero_fails_and_names_the_line(tmp_path):
    for write in ("contentOffset = target", "contentView.scroll(to: target)", "scroll(contentView, to: target)"):
        body = COMPLIANT_SURFACE.replace("contentOffset = CGPoint(x: 0, y: offset)", write) if "contentOffset" in write else COMPLIANT_SURFACE.replace(
            "contentView.scroll(to: CGPoint(x: 0, y: offset))", write
        )
        found = css.scan(_surface(tmp_path / write[:6], body))
        assert len(found) == 1 and found[0].startswith(f"{SURFACE}:") and "x: 0" in found[0], write


def test_the_clip_view_gate_may_forward_a_user_scroll(tmp_path):
    assert "super.scroll(clipView, to: point)" in COMPLIANT_SURFACE
    assert css.scan(_surface(tmp_path)) == []


def test_a_surface_that_can_pan_sideways_fails(tmp_path):
    ios = COMPLIANT_SURFACE.replace("CGSize(width: bounds.width, height: documentHeight)", "CGSize(width: contentWidth, height: documentHeight)")
    found = css.scan(_surface(tmp_path / "ios", ios))
    assert len(found) == 1 and "iOS content size" in found[0]
    scroller = COMPLIANT_SURFACE.replace("hasHorizontalScroller = false", "hasHorizontalScroller = true")
    found = css.scan(_surface(tmp_path / "scroller", scroller))
    assert len(found) == 1 and "hasHorizontalScroller = false" in found[0]
    document = COMPLIANT_SURFACE.replace("width: contentView.bounds.width", "width: widest")
    found = css.scan(_surface(tmp_path / "document", document))
    assert len(found) == 1 and "contentView.bounds.width" in found[0]


def test_the_opt_out_marker_waives_the_line(tmp_path):
    body = COMPLIANT_SURFACE.replace("contentOffset = CGPoint(x: 0, y: offset)", "contentOffset = target // chat-scroll: ok")
    assert css.scan(_surface(tmp_path, body)) == []


def test_the_real_tree_is_clean():
    assert css.scan(REPO / "apps" / "apple") == []


def _app(tmp_path, files):
    root = tmp_path / "ios"
    for name, body in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")
    return root


GUARDED_OPEN = (
    "extension ChatModel {\n"
    "    func acceptsSnapshot(_ next: TimelineSnapshot) -> Bool {\n"
    "        if next.rows.isEmpty, !rows.isEmpty, !next.provesEmptyConversation { return false }\n"
    "        return true\n"
    "    }\n"
    "}\n"
)
UNGUARDED_OPEN = GUARDED_OPEN.replace(", !next.provesEmptyConversation", "")


def test_a_route_that_builds_its_model_outside_the_cache_fails(tmp_path):
    root = _app(tmp_path, {
        "App/RootDestinations.swift": "ModelHost { ChatModel(bot: bot, links: links, roster: roster) } content: { ChatView(model: $0) }\n",
        MODEL_CACHE: "final class ChatModelCache {\n    func model() -> ChatModel { ChatModel(bot: bot, links: links, roster: roster) }\n}\n",
    })
    found = css.scan(root)
    assert len(found) == 1
    assert found[0].startswith("App/RootDestinations.swift:1:") and "ChatModelCache" in found[0]


def test_a_route_that_goes_through_the_cache_passes(tmp_path):
    root = _app(tmp_path, {
        "App/RootDestinations.swift": "ModelHost { chatModels.model(for: bot, links: links, roster: roster) } content: { ChatView(model: $0) }\n",
        MODEL_CACHE: "final class ChatModelCache {\n    func model() -> ChatModel { ChatModel(bot: bot, links: links, roster: roster) }\n}\n",
        css.MODEL_OPEN: GUARDED_OPEN,
    })
    assert css.scan(root) == []


def test_assigning_an_empty_rows_array_to_the_chat_model_fails(tmp_path):
    body = (
        "final class ChatModel {\n"
        "    private(set) var rows: [ChatRow] = []\n"
        "    func reset() {\n"
        "        rows = []\n"
        "        assignIfChanged(\\.rowIDs, [])\n"
        "        publish([])\n"
        "    }\n"
        "}\n"
    )
    found = css.scan(_app(tmp_path, {"App/ChatModel.swift": body, css.MODEL_OPEN: GUARDED_OPEN}))
    assert [entry.split(":")[1] for entry in found] == ["4", "5", "6"]


def test_an_empty_rows_assignment_with_the_opt_out_marker_passes(tmp_path):
    body = "final class ChatModel {\n    func reset() {\n        rows = [] // chat-rows: ok\n    }\n}\n"
    assert css.scan(_app(tmp_path, {"App/ChatModel.swift": body, css.MODEL_OPEN: GUARDED_OPEN})) == []


def test_a_snapshot_gate_that_lets_an_unproven_empty_snapshot_through_fails(tmp_path):
    found = css.scan(_app(tmp_path, {css.MODEL_OPEN: UNGUARDED_OPEN}))
    assert len(found) == 1 and "provesEmptyConversation" in found[0]
    assert css.scan(_app(tmp_path, {css.MODEL_OPEN: GUARDED_OPEN})) == []
