import PalBlackBox
import PalChat
import PalProtocol

enum BlackBoxInput {
    static let composer = "composer"
}

enum ChatRowRecording {
    struct Change: Equatable {
        let change: BlackBoxRowChange
        let row: ChatRow
    }

    static func kind(of row: ChatRow) -> BlackBoxRowKind? {
        switch row.kind {
        case .user: .user
        case .assistant: .assistant
        case .clarifyAnswered: .clarifyAnswered
        case .clarify(let prompt): prompt.kind == .approval ? .approval : prompt.kind == .clarify ? .clarify : nil
        case .secureForm, .connection, .noProvider, .notice, .botThread, .imageGeneration, .routineOffer: nil
        }
    }

    static func text(of row: ChatRow) -> String? {
        guard !row.isStreaming else { return nil }
        switch row.kind {
        case .user(let text, _): return row.images.isEmpty ? BlackBoxText.owner(text) : nil
        case .assistant(let parsed): return parsed.source
        default: return nil
        }
    }

    static func submission(of row: ChatRow) -> String? {
        guard case .user = row.kind, row.id.hasPrefix(submissionPrefix) else { return nil }
        return String(row.id.dropFirst(submissionPrefix.count))
    }

    static func changes(from old: [ChatRow], to new: [ChatRow]) -> [Change] {
        let previous = Dictionary(old.map { ($0.id, $0) }, uniquingKeysWith: { first, _ in first })
        let current = Set(new.map(\.id))
        var changes = old.filter { !current.contains($0.id) && kind(of: $0) != nil }.map { Change(change: .removed, row: $0) }
        for row in new where kind(of: row) != nil {
            guard let before = previous[row.id] else {
                changes.append(Change(change: .drawn, row: row))
                continue
            }
            if before != row { changes.append(Change(change: .changed, row: row)) }
        }
        return changes
    }

    private static let submissionPrefix = "submission:"
}

extension BlackBoxRecording {
    func rows(from old: [ChatRow], to new: [ChatRow]) {
        for entry in ChatRowRecording.changes(from: old, to: new) {
            guard let kind = ChatRowRecording.kind(of: entry.row) else { continue }
            row(entry.change, key: entry.row.id, kind: kind, submission: ChatRowRecording.submission(of: entry.row), text: ChatRowRecording.text(of: entry.row))
        }
    }
}
