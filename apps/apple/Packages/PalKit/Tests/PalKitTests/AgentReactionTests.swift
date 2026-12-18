import Foundation
@testable import PalChat
import PalProtocol
import Testing

private func reactions(_ entries: [(emoji: String, author: String)]) -> JSONValue {
    .object(["reactions": .array(entries.map { .object(["emoji": .string($0.emoji), "author": .string($0.author), "at": 1.0]) })])
}

private func owner(_ id: String, _ text: String, metadata: JSONValue? = nil) -> TimelineEntryWire {
    TimelineEntryWire(id: id, role: .user, text: text, displayMetadata: metadata, rowID: Int(id.dropFirst()))
}

private func badges(_ entries: [TimelineEntryWire]) -> [String: String?] {
    var timeline = Timeline()
    timeline.mergeNewest(TimelinePageWire(entries: entries, older: nil, revision: "r"))
    return Dictionary(uniqueKeysWithValues: timeline.rows(links: []).map { ($0.item.id, $0.agentReaction) })
}

@Suite("A bot's silent emoji shows as a badge on the owner's message")
struct AgentReactionTests {
    @Test func aStoredAgentReactionDecodesFromTheTimelineWire() throws {
        let json = #"""
        {"id":"u2","role":"user","text":"like tin nhan tau xem nao","row_id":2,
         "display_metadata":{"reactions":[{"emoji":"👍","author":"agent","at":1796840054.5}]}}
        """#
        let wire = try JSONDecoder().decode(TimelineEntryWire.self, from: Data(json.utf8))
        #expect(wire.agentReaction == "👍")
    }

    @Test func theBadgeLandsOnTheMessageTheReactionIsStoredOn() {
        let shown = badges([
            owner("u1", "ngon"),
            owner("u2", "like tin nhan tau xem nao", metadata: reactions([("👍", "agent")])),
        ])
        #expect(shown["u2"] == .some("👍"))
        #expect(shown["u1"] == .some(nil))
    }

    @Test func aBatchedSendBadgesOnlyItsLastMessage() {
        let batch = TimelineEntryWire(
            id: "u3", role: .user, text: "one\ntwo",
            displayMetadata: .object([
                "reactions": reactions([("🔥", "agent")])["reactions"]!,
                "admission_ids": ["a", "b"], "part_lengths": [3, 3],
            ]),
            rowID: 3
        )
        let shown = badges([batch]).values.compactMap { $0 }
        #expect(shown == ["🔥"])
    }

    @Test(arguments: [
        JSONValue?.none,
        .object([:]),
        reactions([]),
        reactions([("", "agent")]),
        reactions([("👍", "user")]),
    ])
    func noAgentEmojiMeansNoBadge(metadata: JSONValue?) {
        #expect(owner("u1", "thanks", metadata: metadata).agentReaction == nil)
        #expect(badges([owner("u1", "thanks", metadata: metadata)])["u1"] == .some(nil))
    }

    @Test func onlyTheOwnersMessageCarriesTheBadge() {
        let reply = TimelineEntryWire(id: "a1", role: .assistant, text: "hi", displayMetadata: reactions([("👍", "agent")]), rowID: 4)
        #expect(reply.agentReaction == nil)
    }
}
