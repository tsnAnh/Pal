import Foundation
@testable import PalChat
import PalProtocol
import Testing

struct Painted: Equatable {
    let key: RowKey
    let label: String
}

struct SegmentChat {
    var timeline = Timeline()
    private var sequence = 0
    private(set) var frames: [[Painted]] = []

    mutating func resync(page entries: [TimelineEntryWire]) throws {
        sequence += 100
        let snapshot: JSONValue = [
            "session_id": "s1", "replay_epoch": "e1", "last_sequence": .int(sequence), "execution_generation": 1, "running": true,
        ]
        timeline.forceLive(try snapshot.decoded(as: SessionSnapshot.self))
        timeline.mergeNewest(TimelinePageWire(entries: entries, older: nil, revision: "r\(sequence)"))
        record()
    }

    mutating func send(_ type: String, _ payload: JSONValue) {
        sequence += 1
        _ = timeline.apply(SessionEventFrame(
            event: SessionEvent(type: type, payload: payload), sessionID: "s1", seq: sequence, replayEpoch: "e1", executionGeneration: 1
        ))
        record()
    }

    mutating func echo(_ text: String, submission: String) {
        timeline.echoUser(submissionID: submission, text: text)
        record()
    }

    mutating func page(_ entries: [TimelineEntryWire]) {
        timeline.mergeNewest(TimelinePageWire(entries: entries, older: nil, revision: "r\(sequence)"))
        record()
    }

    mutating func start(_ turn: String) { send("message.start", ["turn_id": .string(turn)]) }

    mutating func delta(_ text: String, turn: String, segment: Int, offset: Int) {
        send("message.delta", ["text": .string(text), "turn_id": .string(turn), "segment": .int(segment), "offset": .int(offset)])
    }

    mutating func interim(_ text: String, turn: String, segment: Int, streamed: Bool) {
        send("message.interim", ["text": .string(text), "already_streamed": .bool(streamed), "turn_id": .string(turn), "segment": .int(segment)])
    }

    mutating func tool(_ id: String, name: String = "terminal", result: String = "{\"exit_code\": 0}") {
        send("tool.start", ["tool_id": .string(id), "name": .string(name)])
        send("tool.complete", ["tool_id": .string(id), "name": .string(name), "result": .string(result)])
    }

    mutating func complete(_ text: String, rows: [Int], user: String, final: String) {
        send("message.complete", [
            "text": .string(text), "status": "complete",
            "persisted_turn": [
                "row_ids": .array(rows.map(JSONValue.int)), "complete": true,
                "user_message_uid": .string(user), "final_assistant_message_uid": .string(final),
            ],
        ])
    }

    var labels: [String] { frames.last?.map(\.label) ?? [] }

    private mutating func record() {
        frames.append(timeline.rows(links: []).map { Painted(key: $0.id, label: Self.label($0.item)) })
    }

    private static func label(_ item: TranscriptItem) -> String {
        switch item.content {
        case .user(let text, _): "U:" + text
        case .assistant(let text, _, _): "A:" + text.trimmingCharacters(in: .whitespacesAndNewlines)
        case .clarify(let card): card.isSettled ? "answered:" + (card.prompt.question ?? "") : "clarify-card"
        case .secureForm: "secure-form"
        case .clarifyAnswered(let record): "answered:" + record.question
        case .tool(let call): "tool:" + call.toolID
        case .connection: "connection"
        case .botThread, .botExchange: "thread"
        case .noProvider: "no-provider"
        }
    }
}

func user(_ uid: String, _ text: String, row: Int) -> TimelineEntryWire {
    TimelineEntryWire(id: uid, role: .user, text: text, rowID: row)
}

func assistant(_ uid: String, _ text: String, row: Int, tools: [TimelineToolWire] = [], rows: [Int] = []) -> TimelineEntryWire {
    TimelineEntryWire(id: uid, role: .assistant, text: text, rowID: row, tools: tools, joinedRowIDs: rows)
}

func expectSteady(_ chat: SegmentChat, removable: Set<String> = ["clarify-card"], sourceLocation: SourceLocation = #_sourceLocation) {
    for (index, frame) in chat.frames.enumerated() {
        let labels = frame.map(\.label)
        let repeated = Set(labels.filter { label in labels.count { $0 == label } > 1 })
        #expect(repeated.isEmpty, "frame \(index) paints \(repeated.sorted()) more than once: \(labels)", sourceLocation: sourceLocation)
    }
    for (index, pair) in zip(chat.frames, chat.frames.dropFirst()).enumerated() {
        let (before, after) = pair
        let afterKeys = after.map(\.key)
        for painted in before where !afterKeys.contains(painted.key) && !removable.contains(painted.label) {
            Issue.record("\(painted.label) lost its row identity \(painted.key) at frame \(index + 1): \(after.map(\.label))", sourceLocation: sourceLocation)
        }
        let kept = before.map(\.key).filter(afterKeys.contains)
        let keptAfter = afterKeys.filter(kept.contains)
        #expect(kept == keptAfter, "painted rows reordered at frame \(index + 1): \(before.map(\.label)) -> \(after.map(\.label))", sourceLocation: sourceLocation)
    }
}

private let whichRequest: JSONValue = [
    "kind": "clarify", "prompt_id": "p1", "execution_generation": 1, "question": "Which?", "choices": ["a", "b"],
]

@Suite("Timeline segment identity")
struct TimelineSegmentIdentityTests {
    static let commentary = "Pal đã nhận việc 145 nhưng cần xem hàng đợi trước."
    static let final = "Em đã gửi PixelPop cho anh."

    @Test func streamedCommentarySealedByAnInterimIsNeverPainted() {
        var chat = SegmentChat()
        chat.echo("ship it", submission: "s-1")
        chat.start("t1")
        chat.tool("call-a")
        chat.delta(Self.commentary + "\n\n", turn: "t1", segment: 0, offset: 0)
        chat.interim(Self.commentary, turn: "t1", segment: 0, streamed: true)
        #expect(chat.labels.filter { $0.hasPrefix("A:") }.isEmpty)
        #expect(chat.timeline.live.streamingText.isEmpty)
        chat.tool("call-b")
        chat.delta(Self.final, turn: "t1", segment: 1, offset: 0)
        chat.complete(Self.final, rows: [5526, 5527, 5528, 5529, 5530, 5531], user: "u5526", final: "u5531")
        chat.page([
            user("u5526", "ship it", row: 5526),
            assistant("u5531", Self.final, row: 5531, rows: [5529, 5531]),
        ])
        #expect(chat.labels.filter { $0.hasPrefix("A:") } == ["A:" + Self.final])
        #expect(!chat.frames.contains { $0.contains { $0.label == "A:" + Self.commentary } })
        expectSteady(chat, removable: ["clarify-card", "tool:call-a", "tool:call-b"])
    }

    @Test func commentaryDeliveredOnlyAsAnInterimNeverPaints() {
        var chat = SegmentChat()
        chat.echo("rotate the key", submission: "s-1")
        chat.start("t1")
        chat.interim("Rotating key sk-***.", turn: "t1", segment: 0, streamed: false)
        chat.tool("call-a")
        chat.delta(Self.final, turn: "t1", segment: 1, offset: 0)
        chat.complete(Self.final, rows: [10, 11, 12, 13], user: "u10", final: "u13")
        chat.page([user("u10", "rotate the key", row: 10), assistant("u13", Self.final, row: 13, rows: [11, 13])])
        #expect(chat.labels.filter { $0.hasPrefix("A:") } == ["A:" + Self.final])
        #expect(!chat.frames.contains { $0.contains { $0.label.contains("Rotating") } })
    }

    @Test func commentaryStreamedWithoutAnInterimIsDroppedWhenTheToolStarts() {
        var chat = SegmentChat()
        chat.echo("go", submission: "s-1")
        chat.start("t1")
        chat.delta(Self.commentary + "\n", turn: "t1", segment: 0, offset: 0)
        #expect(chat.timeline.live.streamingText == Self.commentary + "\n")
        chat.send("tool.start", ["tool_id": "call-a", "name": "terminal"])
        #expect(chat.timeline.live.streamingText.isEmpty)
        #expect(chat.labels.filter { $0.hasPrefix("A:") }.isEmpty)
        chat.send("tool.complete", ["tool_id": "call-a", "name": "terminal", "result": "{}"])
        chat.delta(Self.final, turn: "t1", segment: 0, offset: 40)
        chat.complete(Self.final, rows: [1, 2, 3, 4], user: "u1", final: "u4")
        chat.page([user("u1", "go", row: 1), assistant("u4", Self.final, row: 4, rows: [2, 4])])
        #expect(chat.labels.filter { $0.hasPrefix("A:") } == ["A:" + Self.final])
        expectSteady(chat, removable: ["clarify-card", "A:" + Self.commentary, "tool:call-a"])
    }

    @Test func aPageLandingMidTurnNeverLeavesALiveCopyBelowTheReply() {
        var chat = SegmentChat()
        chat.echo("go", submission: "s-1")
        chat.start("t1")
        chat.delta(Self.commentary + " ", turn: "t1", segment: 0, offset: 0)
        chat.interim(Self.commentary, turn: "t1", segment: 0, streamed: true)
        chat.send("tool.start", ["tool_id": "call-a", "name": "terminal"])
        chat.page([user("u1", "go", row: 1)])
        chat.send("tool.complete", ["tool_id": "call-a", "name": "terminal", "result": "{}"])
        chat.delta(Self.final, turn: "t1", segment: 1, offset: 0)
        chat.complete(Self.final, rows: [1, 2, 3, 4], user: "u1", final: "u4")
        chat.page([user("u1", "go", row: 1), assistant("u4", Self.final, row: 4, rows: [2, 4])])
        #expect(chat.labels.filter { $0.hasPrefix("A:") } == ["A:" + Self.final])
        #expect(!chat.frames.contains { $0.contains { $0.label.hasPrefix("A:" + Self.commentary) } })
    }

    @Test func theFinalReplyKeepsItsKeyWhenItsStoredEntryLands() {
        var chat = SegmentChat()
        chat.echo("go", submission: "s-1")
        chat.start("t1")
        chat.interim("Checking sk-***.", turn: "t1", segment: 0, streamed: false)
        chat.send("tool.start", ["tool_id": "call-a", "name": "terminal"])
        chat.send("tool.complete", ["tool_id": "call-a", "name": "terminal", "result": "{}"])
        chat.delta(Self.final, turn: "t1", segment: 1, offset: 0)
        chat.complete(Self.final, rows: [1, 2, 3, 4], user: "u1", final: "u4")
        let settledKey = chat.frames.last?.first { $0.label == "A:" + Self.final }?.key
        #expect(settledKey != nil)
        chat.page([user("u1", "go", row: 1), assistant("u4", Self.final, row: 4, rows: [2, 4])])
        #expect(chat.labels.filter { $0.hasPrefix("A:") } == ["A:" + Self.final])
        #expect(chat.frames.last?.first { $0.label == "A:" + Self.final }?.key == settledKey)
    }

    @Test func aClarifyTurnShowsItsDraftAboveTheCardThenTheAnswerAndTheReplyInPlace() {
        var chat = SegmentChat()
        chat.echo("pick one", submission: "s-1")
        chat.start("t1")
        chat.delta(Self.commentary + "\n", turn: "t1", segment: 0, offset: 0)
        chat.interim(Self.commentary, turn: "t1", segment: 0, streamed: true)
        chat.send("tool.start", ["tool_id": "call-q", "name": "clarify"])
        chat.send("clarify.request", whichRequest)
        #expect(chat.labels == ["U:pick one", "A:" + Self.commentary, "clarify-card"])
        chat.send("clarify.settled", ["prompt_id": "p1"])
        let answer = "{\"responses\": [{\"question\": \"Which?\", \"status\": \"answered\", \"user_response\": [\"b\"]}]}"
        chat.send("tool.complete", ["tool_id": "call-q", "name": "clarify", "result": .string(answer)])
        chat.delta("Got it, b.", turn: "t1", segment: 1, offset: 0)
        chat.complete("Got it, b.", rows: [1, 2, 3, 4], user: "u1", final: "u4")
        chat.page([
            user("u1", "pick one", row: 1),
            assistant("u2", Self.commentary, row: 2, tools: [TimelineToolWire(callID: "call-q", name: "clarify", result: .string(answer))]),
            assistant("u4", "Got it, b.", row: 4),
        ])
        #expect(chat.labels == ["U:pick one", "A:" + Self.commentary, "answered:Which?", "A:Got it, b."])
        expectSteady(chat, removable: [])
    }

    @Test func aDraftBeforeAnApprovalCardStaysAboveIt() {
        var chat = SegmentChat()
        chat.echo("send it", submission: "s-1")
        chat.start("t1")
        chat.delta(Self.commentary + "\n", turn: "t1", segment: 0, offset: 0)
        chat.interim(Self.commentary, turn: "t1", segment: 0, streamed: true)
        chat.send("tool.start", ["tool_id": "call-x", "name": "terminal"])
        #expect(chat.labels == ["U:send it"])
        chat.send("approval.request", [
            "kind": "approval", "prompt_id": "p2", "execution_generation": 1, "question": "Send this message?", "command": "hi",
            "draft": ["text": "hi"], "choices": ["once", "deny"],
        ])
        #expect(chat.labels == ["U:send it", "A:" + Self.commentary, "clarify-card"])
        chat.send("approval.settled", ["prompt_id": "p2"])
        chat.send("tool.complete", ["tool_id": "call-x", "name": "terminal", "result": "{}"])
        #expect(chat.labels == ["U:send it", "A:" + Self.commentary])
        expectSteady(chat)
    }

    @Test func aDraftDeliveredOnlyAsAnInterimStaysAboveTheClarifyCardThatFollows() {
        var chat = SegmentChat()
        chat.echo("pick one", submission: "s-1")
        chat.start("t1")
        chat.interim(Self.commentary, turn: "t1", segment: 0, streamed: false)
        #expect(chat.labels == ["U:pick one"])
        chat.send("tool.start", ["tool_id": "call-q", "name": "clarify"])
        chat.send("clarify.request", whichRequest)
        #expect(chat.labels == ["U:pick one", "A:" + Self.commentary, "clarify-card"])
    }

    @Test func aStoredEntryPaintsItsDraftAboveTheClarifyCardItAsked() {
        let answer = "{\"responses\": [{\"question\": \"Which?\", \"status\": \"answered\", \"user_response\": [\"b\"]}]}"
        var chat = SegmentChat()
        chat.page([
            user("u1", "pick one", row: 1),
            assistant("u2", Self.commentary, row: 2, tools: [TimelineToolWire(callID: "call-q", name: "clarify", result: .string(answer))]),
        ])
        #expect(chat.labels == ["U:pick one", "A:" + Self.commentary, "answered:Which?"])
    }

    @Test func aSettledApprovalFormLeavesNoCardBehindOnceTheTurnSettles() {
        var chat = SegmentChat()
        chat.echo("clean up", submission: "s-1")
        chat.start("t1")
        chat.send("tool.start", ["tool_id": "call-x", "name": "terminal"])
        chat.send("approval.request", [
            "kind": "approval", "prompt_id": "p2", "execution_generation": 1, "question": "Send this message?", "command": "hi",
            "draft": ["text": "hi"], "choices": ["once", "deny"],
        ])
        chat.send("approval.settled", ["prompt_id": "p2"])
        chat.send("tool.complete", ["tool_id": "call-x", "name": "terminal", "result": "{\"error\": \"denied\"}"])
        chat.delta("Skipped it.", turn: "t1", segment: 0, offset: 0)
        chat.complete("Skipped it.", rows: [1, 2, 3, 4], user: "u1", final: "u4")
        chat.page([
            user("u1", "clean up", row: 1),
            assistant("u4", "Skipped it.", row: 4, tools: [TimelineToolWire(callID: "call-x", name: "terminal")], rows: [2, 4]),
        ])
        #expect(chat.labels == ["U:clean up", "A:Skipped it."])
        expectSteady(chat)
    }

    @Test func aHiddenMachineNoticeArrivingMidTurnLeavesOneReplyInPlace() {
        let notice = "[IMPORTANT: Background process proc_1 exited with code 0]"
        var chat = SegmentChat()
        chat.echo("build it", submission: "s-1")
        chat.start("t1")
        chat.delta(Self.commentary, turn: "t1", segment: 0, offset: 0)
        chat.interim(Self.commentary, turn: "t1", segment: 0, streamed: true)
        chat.tool("call-a")
        chat.send("input.absorbed", ["turn_id": "t1", "message_uid": "u3", "text": .string(notice), "display_kind": "process_complete"])
        chat.delta(Self.final, turn: "t1", segment: 2, offset: 0)
        chat.complete(Self.final, rows: [1, 2, 3, 4, 5], user: "u1", final: "u5")
        chat.page([
            user("u1", "build it", row: 1),
            TimelineEntryWire(id: "u3", role: .notice, text: notice, displayKind: "process_complete", rowID: 3),
            assistant("u5", Self.final, row: 5, rows: [2, 5]),
        ])
        #expect(chat.labels.filter { $0.hasPrefix("A:") } == ["A:" + Self.final])
        #expect(chat.labels.first == "U:build it")
    }

    @Test func twoIdenticalRepliesFromSeparateTurnsBothStay() {
        var chat = SegmentChat()
        chat.echo("ping", submission: "s-1")
        chat.start("t1")
        chat.delta("On it.", turn: "t1", segment: 0, offset: 0)
        chat.interim("On it.", turn: "t1", segment: 0, streamed: true)
        chat.tool("call-a")
        chat.delta("On it.", turn: "t1", segment: 1, offset: 0)
        chat.complete("On it.", rows: [1, 2, 3, 4], user: "u1", final: "u4")
        let turnOne = [user("u1", "ping", row: 1), assistant("u4", "On it.", row: 4, rows: [2, 4])]
        chat.page(turnOne)
        chat.echo("ping again", submission: "s-2")
        chat.start("t2")
        chat.delta("On it.", turn: "t2", segment: 0, offset: 0)
        chat.complete("On it.", rows: [5, 6], user: "u5", final: "u6")
        chat.page(turnOne + [user("u5", "ping again", row: 5), assistant("u6", "On it.", row: 6)])
        #expect(chat.labels.filter { $0.hasPrefix("A:") || $0.hasPrefix("U:") } == ["U:ping", "A:On it.", "U:ping again", "A:On it."])
        #expect(Set(chat.frames.last?.map(\.key) ?? []).count == chat.frames.last?.count)
    }

    @Test func oneTurnWithInterimToolAndFinalPaintsOneAssistantBubbleLiveAndStored() {
        var chat = SegmentChat()
        chat.echo("look it up", submission: "s-1")
        chat.start("t1")
        chat.delta("Let me check.", turn: "t1", segment: 0, offset: 0)
        chat.interim("Let me check.", turn: "t1", segment: 0, streamed: true)
        chat.send("tool.start", ["tool_id": "call-a", "name": "search"])
        chat.send("tool.complete", ["tool_id": "call-a", "name": "search", "result": "{}"])
        chat.delta("It is sunny.", turn: "t1", segment: 1, offset: 0)
        #expect(chat.timeline.live.streamingText == "It is sunny.")
        chat.complete("It is sunny.", rows: [1, 2, 3, 4], user: "u1", final: "u4")
        let assistants = { (chat: SegmentChat) in chat.frames.map { $0.filter { $0.label.hasPrefix("A:") }.count } }
        #expect(assistants(chat).allSatisfy { $0 <= 1 })
        chat.page([user("u1", "look it up", row: 1), assistant("u4", "It is sunny.", row: 4, rows: [2, 4])])
        #expect(chat.labels.filter { $0.hasPrefix("A:") } == ["A:It is sunny."])
        #expect(assistants(chat).allSatisfy { $0 <= 1 })
    }

    @Test func streamedDeltasOfOneMessageGrowOneBubbleThatCompleteSeals() {
        var chat = SegmentChat()
        chat.echo("hi", submission: "s-1")
        chat.start("t1")
        chat.delta("Hel", turn: "t1", segment: 0, offset: 0)
        #expect(chat.timeline.live.streamingText == "Hel")
        chat.delta("lo ", turn: "t1", segment: 0, offset: 3)
        chat.delta("there", turn: "t1", segment: 0, offset: 6)
        #expect(chat.timeline.live.streamingText == "Hello there")
        #expect(chat.labels == ["U:hi"])
        chat.complete("Hello there", rows: [1, 2], user: "u1", final: "u2")
        #expect(chat.timeline.live.streamingText.isEmpty)
        #expect(chat.labels == ["U:hi", "A:Hello there"])
        let key = chat.frames.last?.last?.key
        chat.page([user("u1", "hi", row: 1), assistant("u2", "Hello there", row: 2)])
        #expect(chat.labels == ["U:hi", "A:Hello there"])
        #expect(chat.frames.last?.last?.key == key)
    }

    @Test func threeRepliesFromSeparateTurnsStayThreeBubblesLiveAndStored() {
        var chat = SegmentChat()
        let stored = [
            user("u1", "first", row: 1), assistant("u2", "One.", row: 2),
            user("u3", "second", row: 3), assistant("u4", "Two.", row: 4),
            user("u5", "third", row: 5), assistant("u6", "Three.", row: 6),
        ]
        for (index, text) in ["One.", "Two.", "Three."].enumerated() {
            chat.echo(["first", "second", "third"][index], submission: "s-\(index)")
            chat.start("t\(index)")
            chat.delta(text, turn: "t\(index)", segment: 0, offset: 0)
            chat.complete(text, rows: [index * 2 + 1, index * 2 + 2], user: "u\(index * 2 + 1)", final: "u\(index * 2 + 2)")
        }
        #expect(chat.labels == ["U:first", "A:One.", "U:second", "A:Two.", "U:third", "A:Three."])
        chat.page(stored)
        #expect(chat.labels == ["U:first", "A:One.", "U:second", "A:Two.", "U:third", "A:Three."])
        expectSteady(chat)
    }
}
