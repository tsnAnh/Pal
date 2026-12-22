import Foundation
@testable import PalChat
import PalProtocol
import Testing

struct TimelineFoldingTests {
    private func link(anchor: String, covered: [String]) -> BotThreadLink {
        BotThreadLink(
            anchorUID: anchor,
            threadID: "bt_x",
            exchangeID: "out:aa",
            kind: .messaged,
            counterpart: BotThreadParticipant(key: "local:beta", isSelf: false, localProfile: "beta", displayName: "Beta", handle: "beta"),
            coveredUIDs: covered,
            count: covered.count
        )
    }

    private func timeline(_ ids: [String]) -> Timeline {
        var timeline = Timeline()
        let entries = ids.map { TimelineEntryWire(id: $0, role: .assistant, text: $0) }
        timeline.mergeNewest(TimelinePageWire(entries: entries, older: nil, revision: "r"))
        return timeline
    }

    @Test func aFoldSitsAtItsEarliestMemberAndKeepsThatRowKey() {
        let timeline = timeline(["a", "call", "b", "ack", "c"])
        let plain = timeline.rows(links: [])
        let folded = timeline.rows(links: [link(anchor: "ack", covered: ["call", "ack"])])
        #expect(folded.map(\.item.id) == ["a", "bot-thread:ack", "b", "c"])
        #expect(folded[1].id == plain[1].id)
        #expect(folded.map(\.id) == [plain[0].id, plain[1].id, plain[2].id, plain[4].id])
    }

    @Test func aLateAnchorJoinsTheFoldWithoutMovingIt() {
        let timeline = timeline(["a", "call", "b"])
        let before = timeline.rows(links: [link(anchor: "ack", covered: ["call", "ack"])])
        var grown = timeline
        grown.mergeNewest(TimelinePageWire(
            entries: ["a", "call", "b", "ack"].map { TimelineEntryWire(id: $0, role: .assistant, text: $0) },
            older: nil,
            revision: "r2"
        ))
        let after = grown.rows(links: [link(anchor: "ack", covered: ["call", "ack"])])
        #expect(before.map(\.id) == after.map(\.id))
        #expect(after.map(\.item.id) == ["a", "bot-thread:ack", "b"])
    }

    private func sendTurn() throws -> Timeline {
        let page = """
        {"entries": [
          {"id": "u1", "role": "user", "text": "tell beta"},
          {"id": "done", "role": "assistant", "text": "Asked beta.",
           "tools": [{"call_id": "c1", "name": "message_agent", "uid": "ack"}]},
          {"id": "wake", "role": "user", "text": "beta replied", "display_kind": "process_complete"}
        ], "older": null, "revision": "r"}
        """
        var timeline = Timeline()
        timeline.mergeNewest(try JSONDecoder().decode(TimelinePageWire.self, from: Data(page.utf8)))
        return timeline
    }

    @Test func aSendLinkShowsAtItsHiddenToolRowAndKeepsTheReply() throws {
        let timeline = try sendTurn()
        let rows = timeline.rows(links: [link(anchor: "ack", covered: ["call", "ack", "wake"])])
        #expect(rows.map(\.item.id) == ["u1", "bot-thread:ack", "done"])
        guard case .botThread = rows.dropFirst().first?.item.content else {
            Issue.record("the send must paint as a bot thread link")
            return
        }
    }

    @Test func aToolRowNoLinkClaimsStaysHidden() throws {
        let timeline = try sendTurn()
        #expect(timeline.rows(links: []).map(\.item.id) == ["u1", "done"])
        #expect(timeline.rows(links: [link(anchor: "other", covered: ["other"])]).map(\.item.id) == ["u1", "done"])
    }
}
