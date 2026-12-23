@testable import PalChat
import Foundation
import PalBlackBox
import PalProtocol
import Testing

private let deadline = Duration.seconds(3)

private struct OpenChat {
    let gateway: FakeGateway
    let script: TimelineScript
    let session: ChatSession
}

private func openChat(box: BlackBox) async throws -> OpenChat {
    let script = TimelineScript(entries: entries(1...3))
    let gateway = try await FakeGateway.start(script.handle)
    let session = ChatSession(
        profile: "bot",
        connector: script.connector(gateway.url),
        reconnectPolicy: ReconnectPolicy(initialDelay: .milliseconds(50), maximumDelay: .milliseconds(200)),
        paging: PagingPolicy(freshness: .milliseconds(300), retryBase: 0.05, retryMax: 0.2),
        watchdog: WatchdogPolicy(interval: .seconds(60), maximumInterval: .seconds(60), grace: .seconds(60)),
        blackBox: box
    )
    try await session.start()
    return OpenChat(gateway: gateway, script: script, session: session)
}

private func replyFrame(seq: Int, text: String) -> JSONValue {
    [
        "type": "message.complete", "session_id": .string(TimelineScript.sessionID), "seq": .int(seq),
        "replay_epoch": .string(TimelineScript.epoch),
        "payload": ["text": .string(text), "turn_id": "t-u99", "message_uid": "u99"],
    ]
}

struct ChatSessionBlackBoxTests {
    @Test func aReconnectRecordsTheDropTheReloadedPageAndTheServerTextWithoutAnyMark() async throws {
        let box = BlackBox()
        let chat = try await openChat(box: box)
        chat.script.append([TimelineEntryWire(id: "u99", role: .assistant, text: "made-up reply", turnID: "t-u99", segment: 0)])
        chat.script.lastSequence.withLock { $0 = 2 }
        chat.gateway.dropAll()
        _ = try #require(await waitForTimeline(chat.session, timeout: deadline) { rowTexts($0).contains("made-up reply") })
        chat.gateway.push(replyFrame(seq: 3, text: "made-up second reply"))
        try await Task.sleep(for: .milliseconds(200))
        let entries = box.snapshot().entries.map(\.event)
        let pages = entries.compactMap { event -> BlackBoxPageCause? in
            if case .page(let cause, _, _) = event { cause } else { nil }
        }
        let states = entries.compactMap { event -> BlackBoxConnectionState? in
            if case .connection(let state) = event { state } else { nil }
        }
        #expect(pages.first == .open)
        #expect(pages.contains(.reconnect))
        #expect(states.contains(.attaching))
        #expect(states.last == .live)
        #expect(entries.contains { event in
            if case .server("message.complete", _, let text?) = event { text.length == "made-up second reply".count } else { false }
        })
        #expect(box.snapshot().marks.isEmpty)
        await chat.session.close()
        chat.gateway.stop()
    }

    @Test func aSentMessageIsRecordedAsALengthWithItsSubmissionKey() async throws {
        let box = BlackBox()
        let chat = try await openChat(box: box)
        let entry = OutboxEntry(
            submissionID: "sub-77", botID: "bot", text: "made-up question", attachments: [], createdAt: Date(), state: .pending, attempts: 0
        )
        _ = try await chat.session.submit(entry, files: [])
        let sent = box.snapshot().entries.compactMap { entry -> (String, Int)? in
            if case .send(let key, let text) = entry.event { (key, text.length) } else { nil }
        }
        #expect(sent.count == 1)
        #expect(sent.first?.0 == "sub-77")
        #expect(sent.first?.1 == "made-up question".count)
        await chat.session.close()
        chat.gateway.stop()
    }

    @Test func aSessionWithoutARecorderBehavesTheSame() async throws {
        let script = TimelineScript(entries: entries(1...3))
        let gateway = try await FakeGateway.start(script.handle)
        let session = ChatSession(profile: "bot", connector: script.connector(gateway.url))
        try await session.start()
        #expect(await session.phase != .detached)
        await session.close()
        gateway.stop()
    }
}
