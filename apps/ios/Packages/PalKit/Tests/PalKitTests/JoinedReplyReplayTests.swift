import Foundation
import PalChat
import PalProtocol
import Testing

private let ask = "check the build"
private let started = "The build has started."
private let thread = "A new thread is open for the release."
private let published = "The release thread is published."
private let checking = "Reading the thread first."

private func entry(_ json: [String: JSONValue]) throws -> TimelineEntryWire {
    try JSONDecoder().decode(TimelineEntryWire.self, from: JSONEncoder().encode(JSONValue.object(json)))
}

private func owner() throws -> TimelineEntryWire {
    try entry(["id": "m-ask", "role": "user", "text": .string(ask), "row_id": 1])
}

private let baseTime = 1_760_000_000.0

private func reply(_ id: String, _ text: String, row: Int) throws -> TimelineEntryWire {
    try entry([
        "id": .string(id), "role": "assistant", "text": .string(text), "row_id": .int(row),
        "timestamp": .double(baseTime + Double(row) * 300),
    ])
}

private func settles(_ session: ChatSession, on expected: [Double]) async -> Bool {
    await waitForTimeline(session, timeout: .seconds(3)) { stamps($0) == expected } != nil
}

private func stamps(_ snapshot: TimelineSnapshot) -> [Double] {
    snapshot.rows.compactMap { row in
        guard case .assistant = row.item.content else { return nil }
        return row.item.timestamp?.timeIntervalSince1970
    }
}

private func notice(row: Int) throws -> TimelineEntryWire {
    try entry([
        "id": .string("m-notice-\(row)"), "role": "user", "text": "[IMPORTANT: Background process proc completed.]",
        "display_kind": "process_complete", "row_id": .int(row),
    ])
}

private struct Frame {
    var type: String
    var payload: JSONValue
}

private func noticeTurn(_ turn: String, rows: [Int], uid: String, blocks: [String], streamed: Bool = true) -> [Frame] {
    var frames = [Frame(type: "message.start", payload: ["display_kind": "process_complete"])]
    for (segment, text) in blocks.enumerated() {
        if segment > 0 {
            frames.append(Frame(type: "tool.start", payload: ["tool_id": .string("\(turn)-call"), "name": "terminal"]))
            frames.append(Frame(type: "tool.complete", payload: ["tool_id": .string("\(turn)-call"), "name": "terminal"]))
        }
        guard streamed else { continue }
        frames.append(Frame(type: "message.delta", payload: [
            "text": .string(text), "turn_id": .string(turn), "segment": .int(segment), "offset": 0,
        ]))
    }
    frames.append(Frame(type: "message.complete", payload: [
        "text": .string(blocks.last ?? ""), "status": "complete",
        "persisted_turn": [
            "row_ids": .array(rows.map { .int($0) }), "complete": false,
            "final_assistant_row_id": .int(rows.last ?? 0), "final_assistant_message_uid": .string(uid),
        ],
    ]))
    return frames
}

private final class Chat {
    let script: TimelineScript
    let gateway: FakeGateway
    let session: ChatSession
    private var sequence = 1

    init(stored: [TimelineEntryWire]) async throws {
        let script = TimelineScript(entries: stored)
        self.script = script
        gateway = try await FakeGateway.start(script.handle)
        session = ChatSession(
            profile: "bot", connector: script.connector(gateway.url),
            reconnectPolicy: ReconnectPolicy(initialDelay: .milliseconds(20), maximumDelay: .milliseconds(100))
        )
        try await session.start()
    }

    func store(_ entries: [TimelineEntryWire]) {
        script.entries.withLock { $0 = entries }
    }

    private func numbered(_ frames: [Frame]) -> [JSONValue] {
        frames.map { frame in
            sequence += 1
            return script.event(frame.type, seq: sequence, payload: frame.payload)
        }
    }

    func push(_ frames: [Frame]) {
        for event in numbered(frames) { gateway.push(event) }
    }

    func reconnect(replaying frames: [Frame]) {
        let events = numbered(frames)
        let latest = sequence
        script.override("session.events.since") { _ in
            .result([
                "events": .array(events), "latest_seq": .int(latest), "replay_epoch": .string(TimelineScript.epoch),
                "snapshot_required": false,
            ])
        }
        gateway.dropAll()
    }

    func shows(_ texts: [String], after revision: Int) async -> [String] {
        _ = await waitForTimeline(session) { [script] _ in Self.reads(of: script) > revision }
        let matched = await waitForTimeline(session, timeout: .seconds(2)) { rowTexts($0) == texts }
        if let matched { return rowTexts(matched) }
        return rowTexts(await session.timelineSnapshot)
    }

    var reads: Int { Self.reads(of: script) }

    private static func reads(of script: TimelineScript) -> Int {
        script.count(TimelineWire.pageMethod) + script.count("session.resume")
    }

    func finish() async {
        await session.close()
        gateway.stop()
    }
}

@Suite("Each turn's reply is its own bubble and shows once")
struct JoinedReplyReplayTests {
    @Test(arguments: [true, false])
    func aLiveNoticeReplyShowsOnceAsItsOwnBubbleBelowTheReplyBeforeIt(streamed: Bool) async throws {
        let chat = try await Chat(stored: [try owner(), try reply("m-started", started, row: 2)])
        let reads = chat.reads
        chat.store([
            try owner(), try reply("m-started", started, row: 2), try notice(row: 3), try reply("m-thread", thread, row: 4),
        ])
        chat.push(noticeTurn("t1", rows: [3, 4], uid: "m-thread", blocks: [thread], streamed: streamed))
        let expected = [ask, started, thread]
        #expect(await chat.shows(expected, after: reads) == expected)
        await chat.finish()
    }

    @Test func twoNoticeRepliesFinishedBeforeTheRefreshEachShowOnceAsTheirOwnBubble() async throws {
        let chat = try await Chat(stored: [try owner(), try reply("m-started", started, row: 2)])
        let reads = chat.reads
        chat.store([
            try owner(), try reply("m-started", started, row: 2), try notice(row: 3), try reply("m-thread", thread, row: 4),
            try notice(row: 5), try reply("m-published", published, row: 6),
        ])
        chat.push(
            noticeTurn("t1", rows: [3, 4], uid: "m-thread", blocks: [thread])
                + noticeTurn("t2", rows: [5, 6], uid: "m-published", blocks: [published])
        )
        let expected = [ask, started, thread, published]
        #expect(await chat.shows(expected, after: reads) == expected)
        await chat.finish()
    }

    @Test func aReconnectThatReplaysNoticeTurnsShowsOneBubblePerTurnAndSoDoesAReload() async throws {
        let chat = try await Chat(stored: [try owner(), try reply("m-started", started, row: 2)])
        let separate = [
            try owner(), try reply("m-started", started, row: 2), try notice(row: 3),
            try reply("m-thread", thread, row: 6), try notice(row: 7), try reply("m-published", published, row: 8),
        ]
        chat.store(separate)
        let reads = chat.reads
        chat.reconnect(
            replaying: noticeTurn("t1", rows: [3, 4, 5, 6], uid: "m-thread", blocks: [checking, thread])
                + noticeTurn("t2", rows: [7, 8], uid: "m-published", blocks: [published])
        )
        let expected = [ask, started, thread, published]
        #expect(await chat.shows(expected, after: reads) == expected)
        #expect(await settles(chat.session, on: [baseTime + 600, baseTime + 1800, baseTime + 2400]))
        await chat.finish()
        let reopened = try await Chat(stored: separate)
        #expect(rowTexts(await reopened.session.timelineSnapshot) == expected)
        #expect(stamps(await reopened.session.timelineSnapshot) == [baseTime + 600, baseTime + 1800, baseTime + 2400])
        await reopened.finish()
    }

    @Test(arguments: [true, false])
    func threeRepliesFromSeparateTurnsStayThreeBubblesWithTheirOwnTimestamps(streamed: Bool) async throws {
        let first = try reply("m-started", started, row: 2)
        let second = try reply("m-thread", thread, row: 4)
        let third = try reply("m-published", published, row: 6)
        let page = [try owner(), first, try notice(row: 3), second, try notice(row: 5), third]
        let chat = try await Chat(stored: [try owner()])
        let reads = chat.reads
        chat.store(page)
        chat.push(
            noticeTurn("t0", rows: [2], uid: "m-started", blocks: [started], streamed: streamed)
                + noticeTurn("t1", rows: [3, 4], uid: "m-thread", blocks: [thread], streamed: streamed)
                + noticeTurn("t2", rows: [5, 6], uid: "m-published", blocks: [published], streamed: streamed)
        )
        let expected = [ask, started, thread, published]
        #expect(await chat.shows(expected, after: reads) == expected)
        let stamped = [baseTime + 600, baseTime + 1200, baseTime + 1800]
        #expect(await settles(chat.session, on: stamped))
        await chat.finish()
        let reopened = try await Chat(stored: page)
        #expect(rowTexts(await reopened.session.timelineSnapshot) == expected)
        #expect(stamps(await reopened.session.timelineSnapshot) == stamped)
        await reopened.finish()
    }

    @Test func aTurnWithInterimTextAndAToolPaintsOneReplyLiveAndAfterReopen() async throws {
        let page = [try owner(), try reply("m-thread", thread, row: 4)]
        let chat = try await Chat(stored: [try owner()])
        let reads = chat.reads
        chat.store(page)
        chat.push(noticeTurn("t1", rows: [2, 3, 4], uid: "m-thread", blocks: [checking, thread]))
        let expected = [ask, thread]
        #expect(await chat.shows(expected, after: reads) == expected)
        await chat.finish()
        let reopened = try await Chat(stored: page)
        #expect(rowTexts(await reopened.session.timelineSnapshot) == expected)
        await reopened.finish()
    }

    @Test func aNoticeReplyThatStaysItsOwnMessageShowsOnceBelow() async throws {
        let question = "Should I publish the release thread?"
        let chat = try await Chat(stored: [try owner(), try reply("m-started", started, row: 2)])
        let reads = chat.reads
        chat.store([
            try owner(), try reply("m-started", started, row: 2), try notice(row: 3),
            try entry(["id": "m-question", "role": "assistant", "text": .string(question), "row_id": 4]),
        ])
        chat.push(noticeTurn("t1", rows: [3, 4], uid: "m-question", blocks: [question]))
        let expected = [ask, started, question]
        #expect(await chat.shows(expected, after: reads) == expected)
        await chat.finish()
    }
}
