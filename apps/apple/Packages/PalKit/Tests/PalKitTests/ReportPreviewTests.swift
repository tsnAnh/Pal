import Foundation
import PalBlackBox
import Testing

@testable import PalReport

struct ReportPreviewTests {
    private func busyRun() -> BlackBoxScenario {
        let run = BlackBoxScenario()
        run.box.connection(.live)
        run.at(1_000)
        run.box.tap(input: "composer")
        run.at(2_000)
        run.box.send(key: "submit-1", text: "please store \(ReportFixtures.token) somewhere")
        run.at(500)
        run.box.row(.drawn, key: "row-1", kind: .user, submission: "submit-1", text: ReportFixtures.chatLine)
        run.at(700)
        run.box.row(.drawn, key: "row-2", kind: .assistant, text: "reply with FAKE-CHAT-LINE-BETA")
        run.at(2_000)
        run.box.row(.removed, key: "row-2", kind: .assistant)
        run.at(3_000)
        run.box.server(name: "message.complete", key: "seq:9", text: "later reply FAKE-CHAT-LINE-GAMMA")
        run.at(4_000)
        return run
    }

    @Test func noChatTextOrRawIdentifierReachesThePreview() throws {
        let preview = ReportPreview.make(from: busyRun().box.snapshot(), bytes: 41_000)
        let text = String(bytes: try JSONEncoder().encode(preview), encoding: .utf8) ?? ""
        for forbidden in [ReportFixtures.token, "FAKE-CHAT-LINE", "submit-1", "row-1", "seq:9", "message.complete", "composer"] {
            #expect(!text.contains(forbidden), Comment(rawValue: forbidden))
        }
    }

    @Test func textEventsShowOnlyALengthChip() {
        let preview = ReportPreview.make(from: busyRun().box.snapshot(), bytes: 1)
        let chips = preview.rows.compactMap(\.chip)
        #expect(chips.contains("\(("please store \(ReportFixtures.token) somewhere").count) characters"))
        #expect(chips.contains("\(ReportFixtures.chatLine.count) characters"))
        #expect(preview.rows.filter { $0.chip != nil }.allSatisfy { !$0.text.contains("FAKE") })
    }

    @Test func aSingleCharacterIsSingular() {
        let run = BlackBoxScenario()
        run.box.send(key: "s", text: "x")
        run.at(1_000)
        #expect(ReportPreview.make(from: run.box.snapshot(), bytes: 1).rows.first?.chip == "1 character")
    }

    @Test func rowsAreOrderedByTimeWithRelativeLabels() {
        let preview = ReportPreview.make(from: busyRun().box.snapshot(), bytes: 1)
        let seconds = preview.rows.map(\.seconds)
        #expect(seconds == seconds.sorted())
        #expect(seconds.allSatisfy { $0 <= 0 })
        #expect(preview.rows.last?.timeLabel.hasPrefix("-") == true || preview.rows.last?.timeLabel == "0.0s")
        #expect(preview.rows.allSatisfy { $0.timeLabel.hasSuffix("s") })
        #expect(preview.rows.map(\.id) == Array(0..<preview.rows.count))
    }

    @Test func aMarkIsAFlaggedRowPlacedAmongTheEventsByTime() throws {
        let snapshot = busyRun().box.snapshot()
        let mark = try #require(snapshot.marks.first { $0.kind == .rowVanished })
        let preview = ReportPreview.make(from: snapshot, bytes: 1)
        let flagged = preview.rows.filter(\.flagged)
        #expect(flagged.count == snapshot.marks.count)
        let vanished = try #require(flagged.first { $0.text.contains("vanished") })
        let index = try #require(preview.rows.firstIndex(of: vanished))
        let expectedSeconds = Double(mark.at - snapshot.durationMs) / 1_000
        #expect(abs(vanished.seconds - expectedSeconds) < 0.001)
        #expect(preview.rows[..<index].allSatisfy { $0.seconds <= vanished.seconds })
        #expect(preview.rows[(index + 1)...].allSatisfy { $0.seconds >= vanished.seconds })
        #expect(preview.rows.filter { !$0.flagged }.count == snapshot.entries.count)
    }

    @Test func everyEventKindReadsAsPlainEnglish() {
        let events: [BlackBoxEvent] = [
            .server(name: "tool.start", key: "seq:1", text: nil), .server(name: "anything.else", key: nil, text: nil),
            .send(key: "k", text: MaskedText(length: 5)), .connection(state: .detached), .connection(state: .live),
            .page(cause: .reconnect, rows: 12, trace: "abc123"), .row(change: .changed, key: "r", kind: .clarify, submission: nil, text: nil),
            .tap(input: nil), .tap(input: "composer"), .focus(input: "composer"), .focus(input: nil), .fault(trace: "t1", reason: "timed_out"),
        ]
        let entries = events.enumerated().map { BlackBoxEntry(t: $0.offset * 100, event: $0.element) }
        let snapshot = BlackBoxSnapshot(
            platform: "iOS", capturedAt: Date(), durationMs: 5_000, limits: .standard, stats: BlackBoxStats(), entries: entries
        )
        let preview = ReportPreview.make(from: snapshot, bytes: 2_048)
        for row in preview.rows where !row.flagged {
            #expect(!row.text.isEmpty)
            #expect(row.text.first?.isUppercase == true)
            for raw in ["tool.start", "seq:", "abc123", "t1", "timed_out", "composer", "anything.else", "Optional", "("] {
                #expect(!row.text.contains(raw), Comment(rawValue: row.text))
            }
        }
        #expect(Set(preview.rows.map(\.text)).count == preview.rows.count)
    }

    @Test func theSummaryNamesTheWindowEventsAndSize() {
        let run = busyRun()
        run.at(130_000)
        for _ in 0..<3 { run.box.tap(input: "composer") }
        let snapshot = run.box.snapshot()
        let summary = ReportPreview.make(from: snapshot, bytes: 41 * 1_024).summary
        #expect(summary.label == "Last 2 minutes, \(snapshot.entries.count) events, 41 KB")
        #expect(summary.eventCount == snapshot.entries.count)
    }

    @Test func theSummaryHandlesShortWindowsOneEventAndTinySizes() {
        let run = BlackBoxScenario()
        run.box.tap(input: "composer")
        run.at(30_000)
        let summary = ReportPreview.make(from: run.box.snapshot(), bytes: 10).summary
        #expect(summary.label == "Last 30 seconds, 1 event, 1 KB")
        let empty = ReportPreview.make(from: BlackBoxScenario().box.snapshot(), bytes: 0).summary
        #expect(empty.eventCount == 0)
        #expect(empty.label.hasSuffix("0 events, 0 KB"))
    }
}
