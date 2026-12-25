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

private func diskCopy(of box: BlackBox, store: BlackBoxStore, at url: URL) async throws -> String {
    await box.flush()
    _ = store
    return try String(contentsOf: url, encoding: .utf8)
}

private struct ScratchRecorder {
    let box: BlackBox
    let store: BlackBoxStore
    let url: URL
}

private func scratchRecorder() -> ScratchRecorder {
    let url = FileManager.default.temporaryDirectory.appendingPathComponent("blackbox-\(UUID().uuidString).json")
    let store = BlackBoxStore(fileURL: url)
    return ScratchRecorder(box: BlackBox(store: store), store: store, url: url)
}

private func openChat(box: BlackBox, history: ClosedRange<Int> = 1...3) async throws -> OpenChat {
    let script = TimelineScript(entries: entries(history))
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

    @Test func everyEntryASessionRecordsCarriesItsOwnProfileAsScope() async throws {
        let box = BlackBox()
        let chat = try await openChat(box: box)
        let entry = OutboxEntry(
            submissionID: "sub-78", botID: "bot", text: "made-up question", attachments: [], createdAt: Date(), state: .pending, attempts: 0
        )
        _ = try await chat.session.submit(entry, files: [])
        let scopes = Set(box.snapshot().entries.map(\.scope))
        #expect(scopes == ["bot"])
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

    @Test func aMessageWithOnlyAFileRecordsNoSendAndNoFileName() async throws {
        let recorder = scratchRecorder()
        defer { try? FileManager.default.removeItem(at: recorder.url) }
        let chat = try await openChat(box: recorder.box)
        let file = try OutgoingFile(name: "FAKE-passport-scan-5521.txt", mime: "text/plain", data: Data("made-up body 8842".utf8))
        let entry = OutboxEntry(submissionID: "sub-9", botID: "bot", text: "", attachments: [], createdAt: Date(), state: .pending, attempts: 0)
        _ = try? await chat.session.submit(entry, files: [file])
        let sends = recorder.box.snapshot().entries.filter { if case .send = $0.event { true } else { false } }
        #expect(sends.isEmpty)
        let onDisk = try await diskCopy(of: recorder.box, store: recorder.store, at: recorder.url)
        for secret in ["FAKE-passport-scan-5521", "passport", "8842", "made-up body"] { #expect(!onDisk.contains(secret)) }
        await chat.session.close()
        chat.gateway.stop()
    }

    @Test func aMessageWithTextAndAFileRecordsOnlyTheTextLength() async throws {
        let recorder = scratchRecorder()
        defer { try? FileManager.default.removeItem(at: recorder.url) }
        let chat = try await openChat(box: recorder.box)
        let file = try OutgoingFile(name: "FAKE-statement-3310.txt", mime: "text/plain", data: Data("made-up body 7742".utf8))
        let entry = OutboxEntry(
            submissionID: "sub-8", botID: "bot", text: "made-up note 6613", attachments: [],
            createdAt: Date(), state: .pending, attempts: 0
        )
        _ = try? await chat.session.submit(entry, files: [file])
        let lengths = recorder.box.snapshot().entries.compactMap { entry -> Int? in
            if case .send(_, let text) = entry.event { text.length } else { nil }
        }
        #expect(lengths == ["made-up note 6613".count])
        let onDisk = try await diskCopy(of: recorder.box, store: recorder.store, at: recorder.url)
        for secret in ["FAKE-statement-3310", "statement", "7742", "6613", "made-up note"] { #expect(!onDisk.contains(secret)) }
        await chat.session.close()
        chat.gateway.stop()
    }

    @Test func aBotStampedLineWithNoDisplayKindIsStillNeverRecorded() async throws {
        let recorder = scratchRecorder()
        defer { try? FileManager.default.removeItem(at: recorder.url) }
        let chat = try await openChat(box: recorder.box)
        let line = "Message from \u{1F916} Other Bot (@other-bot): made-up private line 4408"
        chat.gateway.push([
            "type": "input.absorbed", "session_id": .string(TimelineScript.sessionID), "seq": 3,
            "replay_epoch": .string(TimelineScript.epoch),
            "payload": ["text": .string(line), "admission_ids": ["a1"], "message_uid": "bot-2"],
        ])
        try await Task.sleep(for: .milliseconds(300))
        #expect(!recorder.box.snapshot().entries.map(\.event).contains { if case .server(_, _, .some) = $0 { true } else { false } })
        let onDisk = try await diskCopy(of: recorder.box, store: recorder.store, at: recorder.url)
        #expect(!onDisk.contains("4408"))
        await chat.session.close()
        chat.gateway.stop()
    }

    @Test func textFromAnotherBotIsNeverRecordedNotEvenInMemory() async throws {
        let recorder = scratchRecorder()
        defer { try? FileManager.default.removeItem(at: recorder.url) }
        let chat = try await openChat(box: recorder.box)
        let line = "Message from \u{1F916} Other Bot (@other-bot): made-up private line 9917"
        chat.gateway.push([
            "type": "input.absorbed", "session_id": .string(TimelineScript.sessionID), "seq": 3,
            "replay_epoch": .string(TimelineScript.epoch),
            "payload": ["text": .string(line), "admission_ids": ["a1"], "message_uid": "bot-1", "display_kind": "internal_notification"],
        ])
        try await Task.sleep(for: .milliseconds(300))
        let events = recorder.box.snapshot().entries.map(\.event)
        #expect(events.contains { if case .server("input.absorbed", _, nil) = $0 { true } else { false } })
        #expect(!events.contains { if case .server(_, _, .some) = $0 { true } else { false } })
        let onDisk = try await diskCopy(of: recorder.box, store: recorder.store, at: recorder.url)
        for secret in ["9917", "Other Bot", "other-bot", "made-up private line"] { #expect(!onDisk.contains(secret)) }
        await chat.session.close()
        chat.gateway.stop()
    }

    @Test func aReplyInAChatNobodyIsWatchingRecordsNothingAndNoMark() async throws {
        let box = BlackBox()
        let chat = try await openChat(box: box)
        await chat.session.setWatching(false)
        chat.gateway.push(replyFrame(seq: 3, text: "made-up unwatched reply"))
        try await Task.sleep(for: .milliseconds(300))
        let events = box.snapshot().entries.map(\.event)
        #expect(!events.contains { if case .server = $0 { true } else { false } })
        #expect(box.snapshot().marks.isEmpty)
        await chat.session.close()
        chat.gateway.stop()
    }

    @Test func aSendThatCarriesAFileReferenceKeepsNoPathInTheRecorder() async throws {
        let box = BlackBox()
        let chat = try await openChat(box: box)
        let entry = OutboxEntry(
            submissionID: "sub-9", botID: "bot", text: "made-up note\n@file:`/made-up/FAKE-statement-3310.pdf`",
            attachments: [], createdAt: Date(), state: .pending, attempts: 0
        )
        _ = try? await chat.session.submit(entry, files: [])
        let events = box.snapshot().entries.map(\.event)
        #expect(!events.contains { if case .send = $0 { true } else { false } })
        await chat.session.close()
        chat.gateway.stop()
    }

    @Test func anExpiredOlderCursorRecordsTheResetToTheNewestPageAsAResync() async throws {
        let box = BlackBox()
        let chat = try await openChat(box: box, history: 1...100)
        chat.script.entries.withLock { $0 = entries(201...260) }
        await chat.session.wantOlder()
        _ = try #require(await waitForTimeline(chat.session, timeout: deadline) { rowTexts($0).last == "m260" })
        let pages = box.snapshot().entries.compactMap { entry -> BlackBoxPageCause? in
            if case .page(let cause, _, _) = entry.event { cause } else { nil }
        }
        #expect(pages.contains(.resync))
        await chat.session.close()
        chat.gateway.stop()
    }

    @Test func aChatNobodyIsWatchingRecordsNoConnectionOrPageEventsAndReportsItsStateWhenWatchedAgain() async throws {
        let box = BlackBox()
        let chat = try await openChat(box: box)
        await chat.session.setWatching(false)
        let before = box.snapshot().entries.count
        chat.gateway.dropAll()
        _ = try #require(await waitForTimeline(chat.session, timeout: deadline) { !rowTexts($0).isEmpty })
        try await Task.sleep(for: .milliseconds(400))
        let quiet = box.snapshot().entries.dropFirst(before).map(\.event)
        #expect(!quiet.contains { event in
            switch event {
            case .connection, .page: true
            default: false
            }
        })
        await chat.session.setWatching(true)
        let states = box.snapshot().entries.map(\.event).compactMap { event -> BlackBoxConnectionState? in
            if case .connection(let state) = event { state } else { nil }
        }
        #expect(states.last == .live)
        await chat.session.close()
        chat.gateway.stop()
    }
}
