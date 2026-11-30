import Foundation
import PalChat
import PalProtocol
import Testing

private let ask = "check the build"
private let started = "The build has started."
private let thread = "A new thread is open for the release."
private let merged = "The release thread has merged."
private let checking = "Reading the thread first."

private func entry(_ json: [String: JSONValue]) throws -> TimelineEntryWire {
    try JSONDecoder().decode(TimelineEntryWire.self, from: JSONEncoder().encode(JSONValue.object(json)))
}

private func owner() throws -> TimelineEntryWire {
    try entry(["id": "m-ask", "role": "user", "text": .string(ask), "row_id": 1])
}

private func bubble(_ texts: [String], row: Int, rows: [Int] = []) throws -> TimelineEntryWire {
    var json: [String: JSONValue] = [
        "id": "m-reply", "role": "assistant", "text": .string(texts.joined(separator: "\n\n")), "row_id": .int(row),
    ]
    if !rows.isEmpty { json["row_ids"] = .array(rows.map { .int($0) }) }
    return try entry(json)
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

@Suite("A notice reply joined into the bubble above shows once")
struct JoinedReplyReplayTests {
    @Test(arguments: [true, false], [true, false])
    func aLiveNoticeReplyShowsOnlyInsideTheBubbleItJoined(gatewayListsRows: Bool, streamed: Bool) async throws {
        let chat = try await Chat(stored: [try owner(), try bubble([started], row: 2)])
        let reads = chat.reads
        chat.store([
            try owner(), try bubble([started, thread], row: 4, rows: gatewayListsRows ? [2, 4] : []), try notice(row: 3),
        ])
        chat.push(noticeTurn("t1", rows: [3, 4], uid: "m-thread", blocks: [thread], streamed: streamed))
        let expected = [ask, "\(started)\n\n\(thread)"]
        #expect(await chat.shows(expected, after: reads) == expected)
        await chat.finish()
    }

    @Test func twoNoticeRepliesFinishedBeforeTheRefreshEachShowOnce() async throws {
        let chat = try await Chat(stored: [try owner(), try bubble([started], row: 2)])
        let reads = chat.reads
        chat.store([
            try owner(), try bubble([started, thread, merged], row: 6, rows: [2, 4, 6]), try notice(row: 3), try notice(row: 5),
        ])
        chat.push(
            noticeTurn("t1", rows: [3, 4], uid: "m-thread", blocks: [thread])
                + noticeTurn("t2", rows: [5, 6], uid: "m-merged", blocks: [merged])
        )
        let expected = [ask, "\(started)\n\n\(thread)\n\n\(merged)"]
        #expect(await chat.shows(expected, after: reads) == expected)
        await chat.finish()
    }

    @Test func aReconnectThatReplaysNoticeTurnsShowsEachReplyOnceAndSoDoesAReload() async throws {
        let chat = try await Chat(stored: [try owner(), try bubble([started], row: 2)])
        let joined = [
            try owner(), try bubble([started, checking, thread, merged], row: 8, rows: [2, 4, 6, 8]), try notice(row: 3),
            try notice(row: 7),
        ]
        chat.store(joined)
        let reads = chat.reads
        chat.reconnect(
            replaying: noticeTurn("t1", rows: [3, 4, 5, 6], uid: "m-thread", blocks: [checking, thread])
                + noticeTurn("t2", rows: [7, 8], uid: "m-merged", blocks: [merged])
        )
        let expected = [ask, "\(started)\n\n\(checking)\n\n\(thread)\n\n\(merged)"]
        #expect(await chat.shows(expected, after: reads) == expected)
        await chat.finish()
        let reopened = try await Chat(stored: joined)
        #expect(rowTexts(await reopened.session.timelineSnapshot) == expected)
        await reopened.finish()
    }

    @Test func aNoticeReplyThatStaysItsOwnMessageShowsOnceBelow() async throws {
        let question = "Should I merge the release thread?"
        let chat = try await Chat(stored: [try owner(), try bubble([started], row: 2)])
        let reads = chat.reads
        chat.store([
            try owner(), try bubble([started], row: 2), try notice(row: 3),
            try entry(["id": "m-question", "role": "assistant", "text": .string(question), "row_id": 4]),
        ])
        chat.push(noticeTurn("t1", rows: [3, 4], uid: "m-question", blocks: [question]))
        let expected = [ask, started, question]
        #expect(await chat.shows(expected, after: reads) == expected)
        await chat.finish()
    }
}
