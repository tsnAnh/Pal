import Foundation
@testable import PalChat
import PalProtocol
import Testing

private let callAnswer = "{\"responses\": [{\"question\": \"Which?\", \"status\": \"answered\", \"user_response\": [\"b\"]}], \"outcome\": \"submitted\"}"

private let queuedCall = """
{"responses": [{"question": "Which?", "status": "unanswered", "user_response": null}], "outcome": "queued"}
"""

private let request: JSONValue = [
    "kind": "clarify", "prompt_id": "p1", "execution_generation": 1, "question": "Which?", "choices": ["a", "b"],
]

private let queuedRequest: JSONValue = [
    "kind": "clarify", "prompt_id": "cq-0123456789abcdef", "execution_generation": 1, "question": "Pal: Which?", "choices": ["a", "b"],
]

private let storedUser = TimelineEntryWire(id: "u1", role: .user, text: "pick one", rowID: 1)

private func storedAsk(_ uid: String, _ callID: String, row: Int, result: String?) -> TimelineEntryWire {
    let tool = TimelineToolWire(callID: callID, name: "clarify", result: result.map(JSONValue.string))
    return TimelineEntryWire(id: uid, role: .assistant, text: "", rowID: row, tools: [tool])
}

private extension SegmentChat {
    mutating func ask() {
        echo("pick one", submission: "s-1")
        start("t1")
        send("tool.start", ["tool_id": "call-q", "name": "clarify"])
        send("clarify.request", request)
    }

    mutating func answered(_ result: String = callAnswer) {
        send("tool.complete", ["tool_id": "call-q", "name": "clarify", "result": .string(result)])
    }

    mutating func settle(_ promptID: String = "p1") { send("clarify.settled", ["prompt_id": .string(promptID)]) }

    mutating func finish() {
        delta("Got it.", turn: "t1", segment: 1, offset: 0)
        complete("Got it.", rows: [1, 2, 3, 4], user: "u1", final: "u4")
    }
}

private func expectCardStays(_ chat: SegmentChat, sourceLocation: SourceLocation = #_sourceLocation) {
    let carded = chat.frames.map { frame in frame.filter { $0.label == "clarify-card" || $0.label.hasPrefix("answered:") } }
    guard let first = carded.firstIndex(where: { !$0.isEmpty }) else {
        Issue.record("no frame painted a card", sourceLocation: sourceLocation)
        return
    }
    for index in first..<carded.count {
        let labels = chat.frames[index].map(\.label)
        #expect(!carded[index].isEmpty, "frame \(index) lost the card: \(labels)", sourceLocation: sourceLocation)
        #expect(carded[index].count <= 1, "frame \(index) doubles the card: \(labels)", sourceLocation: sourceLocation)
    }
    expectSteady(chat, removable: [], sourceLocation: sourceLocation)
}

@Suite("Timeline clarify card stays")
struct TimelineClarifyStaysTests {
    @Test func settledBeforeTheResultArrives() {
        var chat = SegmentChat()
        chat.ask()
        chat.settle()
        #expect(chat.timeline.live.pendingPrompts.isEmpty)
        chat.answered()
        chat.finish()
        chat.page([storedUser, storedAsk("u2", "call-q", row: 2, result: callAnswer), assistant("u4", "Got it.", row: 4)])
        #expect(chat.labels == ["U:pick one", "answered:Which?", "A:Got it."])
        expectCardStays(chat)
    }

    @Test func aPageWithoutTheResultLandsBetweenSettledAndTheResult() {
        var chat = SegmentChat()
        chat.ask()
        chat.page([storedUser, storedAsk("u2", "call-q", row: 2, result: nil)])
        chat.settle()
        chat.page([storedUser, storedAsk("u2", "call-q", row: 2, result: nil)])
        chat.answered()
        chat.finish()
        expectCardStays(chat)
    }

    @Test func aPageWithTheResultLandsBeforeTheToolCompletes() {
        var chat = SegmentChat()
        chat.ask()
        chat.settle()
        chat.page([storedUser, storedAsk("u2", "call-q", row: 2, result: callAnswer)])
        chat.answered()
        chat.finish()
        #expect(chat.labels == ["U:pick one", "answered:Which?", "A:Got it."])
        expectCardStays(chat)
    }

    @Test func theResultArrivesBeforeSettled() {
        var chat = SegmentChat()
        chat.ask()
        chat.answered()
        chat.settle()
        chat.finish()
        #expect(chat.labels == ["U:pick one", "answered:Which?", "A:Got it."])
        expectCardStays(chat)
    }

    @Test func aMultiQuestionCardTurnsIntoOneAnswerPerQuestionInPlace() {
        let first = "{\"question\": \"Which?\", \"status\": \"answered\", \"user_response\": \"b\"}"
        let second = "{\"question\": \"When?\", \"status\": \"skipped\", \"user_response\": null}"
        let two = "{\"responses\": [\(first), \(second)]}"
        var chat = SegmentChat()
        chat.ask()
        chat.settle()
        chat.answered(two)
        chat.finish()
        #expect(chat.labels == ["U:pick one", "answered:Which?", "answered:When?", "A:Got it."])
        #expect(chat.frames.allSatisfy { frame in frame.filter { $0.label == "clarify-card" }.count <= 1 })
    }

    @Test func aQueuedAnswerKeepsItsCardUntilTheAnswerRowIsStored() {
        var chat = SegmentChat()
        chat.echo("pick one", submission: "s-1")
        chat.start("t1")
        chat.send("tool.start", ["tool_id": "call-q", "name": "clarify"])
        chat.send("clarify.request", queuedRequest)
        chat.answered(queuedCall)
        chat.finish()
        chat.page([storedUser, assistant("u4", "Got it.", row: 4)])
        chat.settle("cq-0123456789abcdef")
        chat.page([storedUser, assistant("u4", "Got it.", row: 4)])
        chat.page([storedUser, assistant("u4", "Got it.", row: 4), storedAsk("u5", "cq-0123456789abcdef", row: 5, result: callAnswer)])
        #expect(chat.labels == ["U:pick one", "A:Got it.", "answered:Which?"])
        expectCardStays(chat)
    }

    @Test func aQueuedCallPaintsNoCardForAQuestionStillWaiting() {
        var chat = SegmentChat()
        chat.echo("pick one", submission: "s-1")
        chat.start("t1")
        chat.send("tool.start", ["tool_id": "call-q", "name": "clarify"])
        chat.answered(queuedCall)
        chat.finish()
        #expect(chat.labels == ["U:pick one", "A:Got it."])
    }

    @Test func aSettledCardIsNotSwallowedByAnOlderTurnsAnswerOnTheFirstPage() {
        var chat = SegmentChat()
        chat.ask()
        chat.settle()
        chat.page([storedUser, storedAsk("u2", "call-old", row: 2, result: callAnswer), user("u3", "again", row: 3)])
        #expect(chat.labels.count { $0 == "answered:Which?" } == 2)
    }

    @Test func aResyncAfterSettledKeepsTheCard() throws {
        var chat = SegmentChat()
        chat.ask()
        chat.page([storedUser])
        chat.settle()
        try chat.resync(page: [storedUser, storedAsk("u2", "call-q", row: 2, result: nil)])
        chat.page([storedUser, storedAsk("u2", "call-q", row: 2, result: callAnswer)])
        #expect(chat.labels == ["U:pick one", "answered:Which?"])
        expectCardStays(chat)
    }

    @Test func aResyncThatMissedTheSettleKeepsTheCard() throws {
        var chat = SegmentChat()
        chat.ask()
        chat.page([storedUser])
        try chat.resync(page: [storedUser])
        #expect(chat.timeline.live.pendingPrompts.isEmpty)
        chat.page([storedUser, storedAsk("u2", "call-q", row: 2, result: callAnswer)])
        #expect(chat.labels == ["U:pick one", "answered:Which?"])
        expectCardStays(chat)
    }

    @Test func aResyncAfterTheResultKeepsTheAnsweredCard() throws {
        var chat = SegmentChat()
        chat.ask()
        chat.page([storedUser])
        chat.settle()
        chat.answered()
        try chat.resync(page: [storedUser])
        chat.page([storedUser, storedAsk("u2", "call-q", row: 2, result: callAnswer)])
        #expect(chat.labels == ["U:pick one", "answered:Which?"])
        expectCardStays(chat)
    }

    @Test func anEarlierStoredAnswerToTheSameQuestionDoesNotSwallowANewCard() {
        let earlier = [storedUser, storedAsk("u2", "call-old", row: 2, result: callAnswer)]
        var chat = SegmentChat()
        chat.page(earlier)
        chat.start("t2")
        chat.send("tool.start", ["tool_id": "call-q", "name": "clarify"])
        chat.send("clarify.request", request)
        chat.settle()
        chat.page(earlier)
        #expect(chat.labels.count { $0 == "clarify-card" || $0 == "answered:Which?" } == 2)
    }
}
