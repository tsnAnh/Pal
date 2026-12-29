import Foundation
import PalProtocol
import Testing

@testable import PalChat

@Suite("Where a routine offer sits in the timeline")
struct OfferAnchorTests {
    private func user(_ id: String) -> TimelineEntryWire { TimelineEntryWire(id: id, role: .user, text: id) }

    private func reply(_ id: String, _ text: String, calls: [String] = [], name: String = "cronjob_manage") -> TimelineEntryWire {
        TimelineEntryWire(id: id, role: .assistant, text: text, tools: calls.map { TimelineToolWire(callID: $0, name: name) })
    }

    private func anchor(_ call: String, _ entries: [TimelineEntryWire]) -> String? {
        var timeline = Timeline()
        timeline.reset(TimelinePageWire(entries: entries, older: nil, revision: "r"))
        let snapshot = timeline.snapshot(version: 1, links: [])
        return snapshot.offerAnchors[call].flatMap { key in snapshot.rows.first { $0.id == key }?.item.id }
    }

    @Test("the offer follows the last reply of its own turn", arguments: ["cronjob_manage", "tool_call"])
    func followsItsTurn(name: String) {
        let entries = [user("u1"), reply("a1", "", calls: ["c1"], name: name), reply("a2", "Every weekday?"), user("u2"), reply("a3", "Later")]
        #expect(anchor("c1", entries) == "a2")
        #expect(anchor("c1", [user("u1"), reply("a2", "Every weekday?", calls: ["c1"], name: name), user("u2")]) == "a2")
    }

    @Test("words sent to a working bot do not split the offer from the reply")
    func steeredTurn() {
        #expect(anchor("c1", [user("u1"), reply("a1", "", calls: ["c1"]), user("u2"), reply("a2", "Done")]) == "a2")
    }

    @Test("a turn with no words leaves the offer under what came before, and other tools make no anchor")
    func silentTurn() {
        let entries = [user("u1"), reply("a1", "", calls: ["c1"])]
        #expect(anchor("c1", entries) == "u1")
        #expect(anchor("c2", [user("u1"), reply("a1", "Hi", calls: ["c2"], name: "terminal")]) == nil)
        #expect(anchor("gone", entries) == nil)
    }

    @Test("the offer waits for the reply of a running turn")
    func runningTurn() {
        let rows = [
            ChatTimelineRow(id: RowKey(value: 1), item: TranscriptItem(id: "u1", content: .user(text: "hi", delivery: .sent))),
            ChatTimelineRow(id: RowKey(value: 2), item: TranscriptItem(
                id: "tool:c1", content: .tool(ToolCall(toolID: "c1", name: "cronjob_manage", status: .finished))
            )),
        ]
        #expect(OfferAnchors.find(in: rows, isRunning: true).isEmpty)
        #expect(OfferAnchors.find(in: rows, isRunning: false) == ["c1": RowKey(value: 1)])
    }
}
