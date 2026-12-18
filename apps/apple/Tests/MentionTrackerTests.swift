import PalProtocol
import Testing

@testable import Pal

@MainActor
@Suite("Mention notices")
struct MentionTrackerTests {
    private static let names = ["atlas": "Atlas", "ember": "Ember"]

    private func record(_ tracker: MentionTracker, _ outcomes: [(String, MentionOutcome.Status)]) {
        tracker.record(outcomes.map { MentionOutcome(botID: $0.0, status: $0.1) }) { Self.names[$0] }
    }

    @Test("a bot new to the chat gets one added line, not a second one on the next message")
    func addedOnce() {
        let tracker = MentionTracker()
        record(tracker, [("atlas", .delivered)])
        #expect(tracker.notices == [MentionNotice(botID: "atlas", name: "Atlas", kind: .added)])
        record(tracker, [("atlas", .delivered)])
        #expect(tracker.notices == [MentionNotice(botID: "atlas", name: "Atlas", kind: .added)])
        tracker.dismiss()
        record(tracker, [("atlas", .delivered)])
        #expect(tracker.notices.isEmpty)
    }

    @Test("an offline bot is reported every time and counts as added")
    func offlineThenDelivered() {
        let tracker = MentionTracker()
        record(tracker, [("ember", .offline)])
        #expect(tracker.notices.map(\.kind) == [.offline])
        record(tracker, [("ember", .delivered)])
        #expect(tracker.notices.map(\.kind) == [.offline])
    }

    @Test("a failed bot is not in the chat, so a later delivery adds it")
    func failedThenDelivered() {
        let tracker = MentionTracker()
        record(tracker, [("ember", .failed)])
        #expect(tracker.notices.map(\.kind) == [.failed])
        tracker.dismiss()
        record(tracker, [("ember", .delivered)])
        #expect(tracker.notices.map(\.kind) == [.added])
    }

    @Test("an outcome for a bot the roster does not know shows nothing")
    func unknownBotIsSilent() {
        let tracker = MentionTracker()
        record(tracker, [("ghost", .delivered)])
        #expect(tracker.notices.isEmpty)
    }
}
