import Foundation
import PalBlackBox

public struct ReportPreview: Sendable, Equatable, Codable {
    public struct Row: Sendable, Equatable, Codable, Identifiable {
        public var id: Int
        public var seconds: Double
        public var timeLabel: String
        public var text: String
        public var chip: String?
        public var flagged: Bool
    }

    public struct Summary: Sendable, Equatable, Codable {
        public var windowSeconds: Int
        public var eventCount: Int
        public var kilobytes: Int
        public var label: String
    }

    public var rows: [Row]
    public var summary: Summary

    public static func make(from snapshot: BlackBoxSnapshot, bytes: Int) -> ReportPreview {
        let timed = snapshot.entries.map { (t: $0.t, order: 0, text: ReportWords.describe($0.event), chip: ReportWords.chip($0.event), flagged: false) }
            + snapshot.marks.map { (t: $0.at, order: 1, text: ReportWords.describe($0), chip: nil, flagged: true) }
        let ordered = timed.enumerated().sorted { ($0.element.t, $0.element.order, $0.offset) < ($1.element.t, $1.element.order, $1.offset) }
        let rows = ordered.enumerated().map { index, item in
            Row(
                id: index,
                seconds: Double(item.element.t - snapshot.durationMs) / 1_000,
                timeLabel: ReportTime.label(milliseconds: item.element.t, endMs: snapshot.durationMs),
                text: item.element.text, chip: item.element.chip, flagged: item.element.flagged
            )
        }
        return ReportPreview(rows: rows, summary: summary(snapshot, bytes: bytes))
    }

    public static func summaryLabel(windowSeconds: Int, events: Int, kilobytes: Int, bundle: Bundle = .main) -> String {
        let minutes = windowSeconds / 60
        let window = windowSeconds >= 60
            ? (minutes == 1 ? dateWords("\(minutes) minute", bundle) : dateWords("\(minutes) minutes", bundle))
            : (windowSeconds == 1 ? dateWords("\(windowSeconds) second", bundle) : dateWords("\(windowSeconds) seconds", bundle))
        let total = String(events)
        let size = String(kilobytes)
        let counted = events == 1 ? dateWords("\(total) event", bundle) : dateWords("\(total) events", bundle)
        return dateWords("Last \(window), \(counted), \(size) KB", bundle)
    }

    private static func summary(_ snapshot: BlackBoxSnapshot, bytes: Int) -> Summary {
        let windowSeconds = max(0, min(snapshot.durationMs, snapshot.limits.windowMs)) / 1_000
        let kilobytes = bytes <= 0 ? 0 : max(1, Int((Double(bytes) / 1_024).rounded()))
        let count = snapshot.entries.count
        return Summary(
            windowSeconds: windowSeconds, eventCount: count, kilobytes: kilobytes,
            label: summaryLabel(windowSeconds: windowSeconds, events: count, kilobytes: kilobytes)
        )
    }
}

enum ReportWords {
    private static let arrivals: [String: String] = [
        "message.start": "A reply started",
        "message.interim": "Part of a reply arrived",
        "message.complete": "A reply arrived",
        "input.absorbed": "Your message was picked up",
        "tool.start": "The bot started a step",
        "tool.complete": "The bot finished a step",
        "clarify.request": "The bot asked a question",
        "clarify.settled": "A question was settled",
        "approval.request": "The bot asked for approval",
        "approval.settled": "An approval was settled",
        "session.info": "The chat details updated",
        "session.replay_gap": "Some earlier updates were missed",
        "error": "The bot reported an error",
        "connection.request": "A connection was requested",
        "connection.update": "A connection changed",
    ]

    private static let connections: [BlackBoxConnectionState: String] = [
        .live: "The chat connection is live",
        .attaching: "Connecting to the chat",
        .resyncing: "Catching up with the chat",
        .detached: "The chat connection was lost",
    ]

    private static let pages: [BlackBoxPageCause: String] = [
        .open: "Opened the chat", .reconnect: "Reloaded the chat after reconnecting", .resync: "Reloaded the latest messages",
        .refresh: "Refreshed the chat", .older: "Loaded older messages",
    ]

    private static let rowSubjects: [BlackBoxRowKind: String] = [
        .user: "Your message", .assistant: "A reply", .clarify: "A question", .clarifyAnswered: "An answered question",
        .approval: "An approval request",
    ]

    private static let rowChanges: [BlackBoxRowChange: String] = [.drawn: "appeared", .changed: "changed", .removed: "disappeared"]

    private static let markWords: [BlackBoxMark.Kind: String] = [
        .rowVanished: "A message vanished and nothing replaced it",
        .textDrawnLate: "Text arrived but showed up late",
        .textNeverDrawn: "Text arrived but never showed",
        .sentTextChanged: "A sent message came back with different text",
        .inputTapNoFocus: "A tap on the message box did not open the keyboard",
    ]

    static func describe(_ event: BlackBoxEvent) -> String {
        switch event {
        case .server(let name, _, _): arrivals[name] ?? "The chat received an update"
        case .send: "You sent a message"
        case .connection(let state): connections[state] ?? "The chat connection changed"
        case .page(let cause, let rows, _): "\(pages[cause] ?? "Loaded the chat"), \(rows) \(rows == 1 ? "message" : "messages")"
        case .row(let change, _, let kind, _, _): "\(rowSubjects[kind] ?? "A message") \(rowChanges[change] ?? "changed")"
        case .tap(let input): input == nil ? "You tapped a text field" : "You tapped the message box"
        case .focus(let input): input == nil ? "The keyboard went away" : "The message box took the keyboard"
        case .fault: "Something went wrong and was recorded"
        }
    }

    static func describe(_ mark: BlackBoxMark) -> String {
        markWords[mark.kind] ?? "Something looked wrong"
    }

    static func chip(_ event: BlackBoxEvent) -> String? {
        let length: Int?
        switch event {
        case .send(_, let text): length = text.length
        case .server(_, _, let text), .row(_, _, _, _, let text): length = text?.length
        default: length = nil
        }
        return length.map { "\($0) \($0 == 1 ? "character" : "characters")" }
    }
}

private func dateWords(_ key: String.LocalizationValue, _ bundle: Bundle) -> String {
    String(localized: key, table: "DateWords", bundle: bundle)
}
