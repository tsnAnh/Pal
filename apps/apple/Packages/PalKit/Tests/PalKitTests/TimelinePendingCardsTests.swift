import Foundation
@testable import PalChat
import PalProtocol
import Testing

private struct Rig {
    var timeline = Timeline()
    private var seq = 0
    private(set) var stored: [TimelineEntryWire] = []
    private var rowID = 0

    init(epoch: String = "e1", prompts: [String] = []) throws {
        try adopt(epoch: epoch, prompts: prompts)
    }

    mutating func adopt(epoch: String, prompts: [String]) throws {
        let cards: [JSONValue] = prompts.map { Self.card($0) }
        let object: JSONValue = ["session_id": "s1", "messages": [], "replay_epoch": .string(epoch), "last_sequence": 0, "prompts": .array(cards)]
        timeline.adoptLive(try object.decoded(as: SessionSnapshot.self))
    }

    static func card(_ id: String) -> JSONValue {
        [
            "kind": "clarify", "prompt_id": .string("cq-\(id)"), "execution_generation": 2,
            "question": .string("Q \(id)?"), "choices": ["Yes", "No"],
        ]
    }

    mutating func send(_ type: String, _ payload: JSONValue) {
        seq += 1
        timeline.apply(SessionEventFrame(event: SessionEvent(type: type, payload: payload), sessionID: "s1", seq: seq, replayEpoch: "e1"))
    }

    mutating func ask(_ id: String) { send("clarify.request", Self.card(id)) }

    mutating func answered(_ id: String) { send("clarify.settled", ["prompt_id": .string("cq-\(id)")]) }

    mutating func store(_ role: TimelineEntryWire.Role, _ text: String, hidden: Bool = false) {
        rowID += 1
        stored.append(TimelineEntryWire(
            id: "e\(rowID)", role: role, text: text, timestamp: 1_000 + Double(rowID), displayKind: hidden ? "hidden" : nil, rowID: rowID
        ))
    }

    mutating func refresh() {
        timeline.mergeNewest(TimelinePageWire(entries: stored, older: nil, revision: "r\(stored.count)"))
    }

    mutating func postLive(_ text: String) {
        store(.user, "[Scheduled task ran]", hidden: true)
        store(.assistant, text)
        send("message.start", [:])
        send("message.complete", [
            "text": .string(text), "status": "complete", "outcome": "completed",
            "persisted_turn": ["row_ids": [.int(rowID)], "complete": false, "final_assistant_row_id": .int(rowID),
                               "final_assistant_message_uid": .string("e\(rowID)"), "submission_id": .string("bot:\(rowID)")],
        ])
    }

    var labels: [String] {
        timeline.rows(links: []).map { row in
            switch row.item.content {
            case .user(let text, _): "user:\(text)"
            case .assistant(let text, _, _): "assistant:\(text)"
            case .clarify(let card): "card:\(card.prompt.question ?? "")"
            default: row.item.id
            }
        }
    }
}

@Suite("Pending question cards sit after every message")
struct TimelinePendingCardsTests {
    private func queuedDay() throws -> Rig {
        var rig = try Rig()
        rig.store(.user, "hello")
        rig.store(.assistant, "ok")
        rig.refresh()
        rig.postLive("Details A")
        rig.ask("A0")
        rig.refresh()
        rig.postLive("Details B")
        rig.ask("B0")
        rig.ask("B1")
        rig.refresh()
        rig.postLive("Details C")
        rig.ask("C0")
        rig.refresh()
        return rig
    }

    private let messages = ["user:hello", "assistant:ok", "assistant:Details A", "assistant:Details B", "assistant:Details C"]
    private let cards = ["card:Q A0?", "card:Q B0?", "card:Q B1?", "card:Q C0?"]

    @Test func questionsQueuedOverTheDayAllTrailTheMessages() throws {
        let rig = try queuedDay()
        #expect(rig.labels == messages + cards)
    }

    @Test func aMessageArrivingAfterAQuestionLandsAboveIt() throws {
        var rig = try Rig()
        rig.store(.user, "hello")
        rig.refresh()
        rig.ask("A0")
        rig.postLive("Later")
        #expect(rig.labels == ["user:hello", "assistant:Later", "card:Q A0?"])
        rig.refresh()
        #expect(rig.labels == ["user:hello", "assistant:Later", "card:Q A0?"])
    }

    @Test func aMessageTypedWhileQuestionsWaitAppearsAboveThem() throws {
        var rig = try Rig()
        rig.store(.user, "hello")
        rig.refresh()
        rig.ask("A0")
        rig.timeline.echoUser(submissionID: "s1", text: "typed")
        #expect(rig.labels == ["user:hello", "user:typed", "card:Q A0?"])
        rig.ask("A1")
        #expect(rig.labels == ["user:hello", "user:typed", "card:Q A0?", "card:Q A1?"])
    }

    @Test func theLiveOrderIsTheOrderTheChatOpensWith() throws {
        let live = try queuedDay()
        var reopened = try Rig(epoch: "e2", prompts: ["A0", "B0", "B1", "C0"])
        for entry in live.stored { reopened.store(entry.role, entry.text, hidden: entry.displayKind != nil) }
        reopened.refresh()
        #expect(live.labels == reopened.labels)
    }

    @Test func answeringOneQuestionLeavesTheOthersInPlace() throws {
        var rig = try queuedDay()
        rig.answered("B0")
        let waiting = ["card:Q A0?", "card:Q B1?", "card:Q C0?"]
        #expect(rig.labels == messages + ["card:Q B0?"] + waiting)
        #expect(rig.timeline.live.pendingPrompts.map(\.question) == ["Q A0?", "Q B1?", "Q C0?"])
        rig.store(.user, "[Answer from the owner]")
        rig.store(.assistant, "Thanks")
        rig.refresh()
        #expect(rig.labels == messages + ["card:Q B0?", "user:[Answer from the owner]", "assistant:Thanks"] + waiting)
    }

    @Test func aResyncKeepsTheQuestionsAfterTheMessages() throws {
        var rig = try queuedDay()
        let before = rig.labels
        let cards: [JSONValue] = ["A0", "B0", "B1", "C0"].map { Rig.card($0) }
        let object: JSONValue = ["session_id": "s1", "messages": [], "replay_epoch": "e3", "last_sequence": 0, "prompts": .array(cards)]
        rig.timeline.forceLive(try object.decoded(as: SessionSnapshot.self))
        #expect(rig.labels == before)
    }
}
