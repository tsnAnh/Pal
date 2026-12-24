import Foundation
@testable import PalChat
import PalProtocol
import Testing

@Suite("A row that turns from hidden to visible keeps its place")
struct HiddenToVisibleOrderTests {
    private static let note = "Note from the planner bot: slot 4 is free."
    private static let ask = "please book slot 4"

    private static func page(askHidden: Bool) -> [TimelineEntryWire] {
        [
            TimelineEntryWire(id: "m1", role: .user, text: "hello", timestamp: 10, rowID: 1),
            TimelineEntryWire(id: "m2", role: .assistant, text: "hi", timestamp: 20, rowID: 2),
            TimelineEntryWire(
                id: "m3", role: .user, text: askHidden ? note : ask, timestamp: 30,
                displayKind: askHidden ? "internal_notification" : nil, rowID: 3
            ),
            TimelineEntryWire(id: "m4", role: .assistant, text: "booked", timestamp: 40, rowID: 4),
            TimelineEntryWire(id: "m5", role: .user, text: "thanks", timestamp: 50, rowID: 5),
        ]
    }

    @Test func aHiddenRowThatBecomesVisibleStaysBetweenItsNeighbours() {
        var timeline = Timeline()
        timeline.mergeNewest(TimelinePageWire(entries: Self.page(askHidden: true), older: nil, revision: "r1"))
        #expect(timeline.rows(links: []).compactMap(\.entryID) == ["m1", "m2", "m4", "m5"])
        timeline.mergeNewest(TimelinePageWire(entries: Self.page(askHidden: false), older: nil, revision: "r2"))
        #expect(timeline.rows(links: []).compactMap(\.entryID) == ["m1", "m2", "m3", "m4", "m5"])
    }

    @Test func aVisibleRowKeepsItsPlaceWhenAFreshSnapshotReplacesTheTimeline() {
        var timeline = Timeline()
        timeline.mergeNewest(TimelinePageWire(entries: Self.page(askHidden: true), older: nil, revision: "r1"))
        timeline.reset(TimelinePageWire(entries: Self.page(askHidden: false), older: nil, revision: "r2"))
        #expect(timeline.rows(links: []).compactMap(\.entryID) == ["m1", "m2", "m3", "m4", "m5"])
    }

    @Test func aRowRestoredFromTheCacheAfterItTurnedVisibleKeepsItsPlace() throws {
        var live = Timeline()
        live.mergeNewest(TimelinePageWire(entries: Self.page(askHidden: true), older: nil, revision: "r1"))
        live.mergeNewest(TimelinePageWire(entries: Self.page(askHidden: false), older: nil, revision: "r2"))
        let cache = try #require(live.cacheable(sessionID: "s1"))
        var restored = Timeline()
        restored.seed(cache)
        #expect(restored.rows(links: []).compactMap(\.entryID) == ["m1", "m2", "m3", "m4", "m5"])
    }

    @Test func aSentMessageSettlesInPlaceWhenItsStoredRowWasWeldedToAHiddenNote() throws {
        var timeline = Timeline()
        let snapshot: JSONValue = ["session_id": "s1", "messages": [], "replay_epoch": "e1", "last_sequence": 0]
        timeline.adoptLive(try snapshot.decoded(as: SessionSnapshot.self))
        timeline.mergeNewest(TimelinePageWire(entries: Self.page(askHidden: true), older: nil, revision: "r1"))
        timeline.echoUser(submissionID: "sub-1", text: Self.ask)
        _ = timeline.apply(SessionEventFrame(
            event: SessionEvent(type: "message.start", payload: ["turn_id": "t1"]), sessionID: "s1", seq: 1, replayEpoch: "e1"
        ))
        timeline.mergeNewest(TimelinePageWire(entries: Self.page(askHidden: false), older: nil, revision: "r2"))
        let rows = timeline.rows(links: []).filter { if case .user = $0.item.content { true } else { false } }
        #expect(rows.compactMap(\.entryID) == ["m1", "m3", "m5"])
    }
}
