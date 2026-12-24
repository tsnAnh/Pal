import Foundation
import PalBlackBox
import PalDiagnostics
import Testing

struct BlackBoxFormatTests {
    private static let token = "sk-live-FAKE-TOKEN-8842"
    private static let line = "made-up private chat line 7731"
    private static let attachment = "FAKE-passport-scan-5521.png"

    private func plantedRun() -> BlackBoxScenario {
        let run = BlackBoxScenario()
        run.box.send(key: "sub-1", text: Self.line)
        run.box.row(.drawn, key: "submission:sub-1", kind: .user, submission: "sub-1", text: Self.line)
        run.at(50)
        run.box.server(name: "message.complete", key: "m1", text: Self.line)
        run.box.server(name: "input.absorbed", key: "a1", text: Self.line)
        run.box.server(name: "tool.complete", key: "t1", text: Self.token)
        run.box.server(name: "clarify.request", key: "p1", text: Self.line)
        run.box.server(name: "auth.submit_credential", key: Self.token, text: Self.token)
        run.box.server(name: "form.request", key: "f1", text: Self.token)
        run.box.server(name: "attachment.upload", key: Self.attachment, text: Self.attachment)
        run.box.row(.drawn, key: "row:m1", kind: .assistant, text: Self.line)
        run.box.fault(trace: "7f3k2m9a", reason: "timeout")
        return run
    }

    @Test func aPlantedTokenAndChatLineAppearNowhereOnDiskOrInLogs() async throws {
        let log = DiagnosticRecorder()
        let url = FileManager.default.temporaryDirectory.appendingPathComponent("blackbox-\(UUID().uuidString).json")
        defer { try? FileManager.default.removeItem(at: url) }
        let fake = BlackBoxClockFake()
        let box = BlackBox(store: BlackBoxStore(fileURL: url, diagnostics: log.diagnostics), diagnostics: log.diagnostics, clock: fake.clock)
        box.send(key: "sub-1", text: Self.line)
        box.row(.drawn, key: "submission:sub-1", kind: .user, submission: "sub-1", text: Self.line)
        box.server(name: "message.complete", key: "m1", text: Self.line)
        box.server(name: "tool.complete", key: "t1", text: Self.token)
        box.server(name: "auth.submit_credential", key: "k", text: Self.token)
        box.server(name: "form.request", key: "f", text: Self.token)
        box.server(name: "attachment.upload", key: "u", text: Self.attachment)
        await box.flush()
        let onDisk = try String(contentsOf: url, encoding: .utf8)
        for secret in [Self.token, Self.line, Self.attachment, "7731", "8842", "5521"] {
            #expect(!onDisk.contains(secret))
            #expect(!log.transcript.contains(secret))
        }
        #expect(onDisk.contains("\"length\":\(Self.line.count)"))
        let reloaded = try #require(await BlackBoxStore(fileURL: url).load())
        #expect(reloaded.entries.allSatisfy { $0.event.plainTexts.isEmpty })
    }

    @Test func printingASnapshotNeverShowsChatText() {
        let snapshot = plantedRun().box.snapshot()
        let printed = [String(describing: snapshot), String(reflecting: snapshot), "\(snapshot.entries)"]
        var dumped = ""
        dump(snapshot, to: &dumped)
        for text in printed + [dumped] {
            #expect(!text.contains(Self.line))
            #expect(!text.contains(Self.token))
        }
    }

    @Test func realTextStaysInMemoryForTheMarks() {
        let entries = plantedRun().box.snapshot().entries
        #expect(entries.contains { $0.event.plainTexts.contains(Self.line) })
    }

    @Test func eventsOutsideTheKnownListAreNeverRecorded() {
        let names = plantedRun().box.snapshot().entries.compactMap { entry -> String? in
            if case .server(let name, _, _) = entry.event { name } else { nil }
        }
        #expect(names == ["message.complete", "input.absorbed", "tool.complete", "clarify.request"])
    }

    @Test func identifiersCarryNoFreeText() {
        let run = BlackBoxScenario()
        run.box.row(.drawn, key: "my private text, with spaces & symbols \(String(repeating: "z", count: 200))", kind: .assistant)
        guard case .row(_, let key, _, _, _)? = run.box.snapshot().entries.first?.event else {
            Issue.record("missing row")
            return
        }
        #expect(key.count == 64)
        #expect(!key.contains(" "))
        #expect(!key.contains(","))
    }

    @Test func theFileReadsBackWithTheSameEventsAndMarks() throws {
        let run = BlackBoxScenario()
        run.box.tap(input: "composer")
        run.at(200)
        run.box.server(name: "message.complete", key: "m1", text: "made-up reply")
        run.at(5_000)
        run.box.row(.drawn, key: "row:m1", kind: .assistant, text: "made-up reply")
        run.at(3_000)
        let snapshot = run.box.snapshot()
        let back = try BlackBoxSnapshot.decode(snapshot.encoded())
        #expect(back.version == 1)
        #expect(back.entries == snapshot.entries)
        #expect(back.marks == snapshot.marks)
        #expect(back.replayedMarks() == snapshot.marks)
        #expect(Set(back.marks.map(\.kind)) == [.inputTapNoFocus, .textDrawnLate])
    }
}

extension BlackBoxEvent {
    var plainTexts: [String] {
        switch self {
        case .server(_, _, let text?), .row(_, _, _, _, let text?), .send(_, let text): [text.plain].compactMap { $0 }
        default: []
        }
    }
}

struct BlackBoxDocumentedShapeTests {
    @Test func aSmallRecordingEncodesToTheDocumentedJson() throws {
        let snapshot = BlackBoxSnapshot(
            platform: "iOS",
            capturedAt: Date(timeIntervalSince1970: 1_800_000_000),
            durationMs: 5_000,
            limits: .standard,
            stats: BlackBoxStats(),
            entries: [
                BlackBoxEntry(t: 100, event: .tap(input: "composer")),
                BlackBoxEntry(t: 4_200, event: .connection(state: .live)),
                BlackBoxEntry(t: 4_300, event: .server(name: "message.complete", key: "seq:7", text: MaskedText(length: 42))),
            ]
        )
        let json = try #require(String(data: snapshot.encoded(), encoding: .utf8))
        let expected = [
            #"{"baseline":{"connection":"live","rows":[],"sends":[]},"capturedAt":1800000000,"durationMs":5000"#,
            #","entries":[{"event":{"tap":{"input":"composer"}},"t":100"#,
            #"},{"event":{"connection":{"state":"live"}},"t":4200"#,
            #"},{"event":{"server":{"key":"seq:7","name":"message.complete","text":{"length":42}}},"t":4300}]"#,
            #","limits":{"eventBudgetMicros":2000,"maxEncodedBytes":262144,"maxEvents":1500,"maxMemoryBytes":1048576"#,
            #","maxPlainCharacters":4000,"pauseMs":10000,"strikesToPause":3,"windowMs":120000}"#,
            #","marks":[{"at":100,"key":"composer","kind":"inputTapNoFocus"}]"#,
            #","platform":"iOS","stats":{"evicted":0,"overruns":0,"pauses":0,"skipped":0},"version":1}"#,
        ].joined()
        #expect(json == expected)
    }
}
