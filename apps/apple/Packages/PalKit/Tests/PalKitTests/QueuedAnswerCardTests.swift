import Foundation
@testable import PalChat
import PalProtocol
import Testing

@Suite("A queued question's answer in the Bot Chat timeline")
struct QueuedAnswerCardTests {
    private static let result = """
    {"responses": [{"question": "Làm theo hướng này nhé?", "status": "answered",
    "user_response": "Duyệt mockup, cho code Compose luôn"}], "outcome": "submitted"}
    """.replacingOccurrences(of: "\n", with: " ")

    private static var page: String {
        let tool: JSONValue = ["call_id": "cq-31cb6ed7cab4abd9", "name": "clarify", "result": .string(result)]
        let entries: JSONValue = [
            ["id": "u1", "role": "user", "text": "[Message from @sender] WARM", "display_kind": "internal_notification"],
            ["id": "a1", "role": "assistant", "text": "DONE"],
            ["id": "answer", "role": "assistant", "text": "", "row_id": 7, "tools": [tool]],
            ["id": "a2", "role": "assistant", "text": "DONE"],
        ]
        let page: JSONValue = ["entries": entries, "older": .null, "revision": "r1"]
        return String(bytes: (try? JSONEncoder().encode(page)) ?? Data(), encoding: .utf8) ?? ""
    }

    private func rows(_ json: String) throws -> [ChatTimelineRow] {
        var timeline = Timeline()
        let snapshot: JSONValue = ["session_id": "s1", "messages": [], "replay_epoch": "e1", "last_sequence": 0]
        timeline.adoptLive(try snapshot.decoded(as: SessionSnapshot.self))
        let page = try JSONDecoder().decode(TimelinePageWire.self, from: Data(json.utf8))
        timeline.mergeNewest(page)
        return timeline.rows(links: [])
    }

    @Test func theAnswerArrivesAsTheSameSettledCardAnInTurnAskLeaves() throws {
        let shown = try rows(Self.page)
        #expect(shown.map(\.item.id) == ["a1", "tool:cq-31cb6ed7cab4abd9#0", "a2"])
        guard case .clarifyAnswered(let record) = shown[1].item.content else {
            Issue.record("the answer row did not become a settled clarify card")
            return
        }
        #expect(record == ClarifyRecord(question: "Làm theo hướng này nhé?", answer: .answered(["Duyệt mockup, cho code Compose luôn"])))
        #expect(ClarifySettled(records: [record]).entries == [
            .init(question: "Làm theo hướng này nhé?", chosen: ["Duyệt mockup, cho code Compose luôn"]),
        ])
    }

    @Test func theCardKeepsItsPlaceWhenTheNewestPageIsFetchedAgain() throws {
        var timeline = Timeline()
        let snapshot: JSONValue = ["session_id": "s1", "messages": [], "replay_epoch": "e1", "last_sequence": 0]
        timeline.adoptLive(try snapshot.decoded(as: SessionSnapshot.self))
        let page = try JSONDecoder().decode(TimelinePageWire.self, from: Data(Self.page.utf8))
        timeline.mergeNewest(page)
        timeline.mergeNewest(page)
        #expect(timeline.rows(links: []).map(\.item.id) == ["a1", "tool:cq-31cb6ed7cab4abd9#0", "a2"])
    }
}
