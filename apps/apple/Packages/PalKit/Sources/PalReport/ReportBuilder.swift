import Foundation
import PalBlackBox

public enum ReportBuilder {
    public static func newKey() -> String {
        UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased()
    }

    public static func make(
        draft: ReportDraft,
        snapshot: BlackBoxSnapshot,
        screenshot: Data?,
        context: ReportContext,
        now: Date = Date(),
        key: String = newKey()
    ) throws -> OutgoingReport {
        let fitted = try BlackBoxFit.body(of: snapshot)
        return OutgoingReport(
            key: key,
            createdAt: now,
            accountID: context.accountID,
            sentence: draft.cleanSentence,
            device: context.device,
            appVersion: context.appVersion,
            build: context.build,
            blackBoxBody: fitted,
            chat: draft.includeChat ? ChatTranscript.text(from: snapshot, scope: draft.chatScope) : nil,
            screenshot: draft.includeScreenshot ? screenshot.flatMap { $0.count <= ReportLimits.screenshotBytes ? $0 : nil } : nil,
            problem: draft.problem
        )
    }
}

enum BlackBoxFit {
    static func body(of snapshot: BlackBoxSnapshot) throws -> String {
        var trimmed = snapshot
        var data = try trimmed.encoded()
        while data.count > ReportLimits.blackBoxBytes, !trimmed.entries.isEmpty {
            trimmed.entries.removeFirst(max(1, trimmed.entries.count / 4))
            let earliest = trimmed.entries.first?.t ?? trimmed.durationMs
            trimmed.marks.removeAll { $0.at < earliest }
            data = try trimmed.encoded()
        }
        guard let text = String(bytes: data, encoding: .utf8) else { throw CocoaError(.fileReadInapplicableStringEncoding) }
        return text
    }
}

enum ChatTranscript {
    static func text(from snapshot: BlackBoxSnapshot, scope: String?) -> String {
        guard let scope else { return "" }
        var lines: [String] = []
        for entry in snapshot.entries where entry.scope == scope {
            guard let (speaker, plain) = spoken(entry.event), !plain.isEmpty else { continue }
            lines.append("\(ReportTime.label(milliseconds: entry.t, endMs: snapshot.durationMs))  \(speaker): \(plain)")
        }
        var kept: [String] = []
        var bytes = 0
        for line in lines.reversed() {
            let cost = line.utf8.count + 1
            guard bytes + cost <= ReportLimits.chatBytes else { break }
            bytes += cost
            kept.append(line)
        }
        return kept.reversed().joined(separator: "\n")
    }

    private static func spoken(_ event: BlackBoxEvent) -> (String, String)? {
        switch event {
        case .send(_, let text):
            return text.plain.map { ("You (sent)", $0) }
        case .row(let change, _, let kind, _, let text):
            guard change != .removed, let plain = text?.plain else { return nil }
            switch kind {
            case .user: return ("You", plain)
            case .assistant: return ("Assistant", plain)
            default: return nil
            }
        case .server(let name, _, let text):
            guard let plain = text?.plain else { return nil }
            return (name == "input.absorbed" ? "You (arrived)" : "Assistant (arrived)", plain)
        default:
            return nil
        }
    }
}

enum ReportTime {
    static func label(milliseconds: Int, endMs: Int) -> String {
        let seconds = Double(milliseconds - endMs) / 1_000
        return seconds >= -0.05 ? "0.0s" : String(format: "%.1fs", seconds)
    }
}
