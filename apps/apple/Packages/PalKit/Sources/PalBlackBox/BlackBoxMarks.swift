import Foundation

public struct BlackBoxMark: Sendable, Equatable, Codable {
    public enum Kind: String, Sendable, Codable, Equatable {
        case rowVanished, textDrawnLate, textNeverDrawn, sentTextChanged, inputTapNoFocus
    }

    public var kind: Kind
    public var at: Int
    public var key: String?
    public var detailMs: Int?

    public init(kind: Kind, at: Int, key: String? = nil, detailMs: Int? = nil) {
        self.kind = kind
        self.at = at
        self.key = key
        self.detailMs = detailMs
    }
}

public struct BlackBoxThresholds: Sendable, Equatable {
    public var replaceMs = 1_500
    public var lateMs = 2_000
    public var focusMs = 1_000
    public var settleMs = 2_000

    public init() {}

    public static let standard = BlackBoxThresholds()
}

public enum BlackBoxMarks {
    static let textArrivals: [String: BlackBoxRowKind] = [
        "message.interim": .assistant, "message.complete": .assistant, "input.absorbed": .user,
    ]

    public static func analyze(
        _ entries: [BlackBoxEntry],
        endMs: Int,
        baseline: BlackBoxBaseline = BlackBoxBaseline(),
        thresholds: BlackBoxThresholds = .standard
    ) -> [BlackBoxMark] {
        var marks = vanished(entries, endMs, baseline, thresholds)
        marks += textTiming(entries, endMs, baseline, thresholds)
        marks += sentTextChanges(entries, baseline)
        marks += tapsWithoutFocus(entries, endMs, baseline, thresholds)
        return marks.sorted { ($0.at, $0.kind.rawValue) < ($1.at, $1.kind.rawValue) }
    }

    private static func vanished(_ entries: [BlackBoxEntry], _ endMs: Int, _ baseline: BlackBoxBaseline, _ limit: BlackBoxThresholds) -> [BlackBoxMark] {
        var marks: [BlackBoxMark] = []
        var state = baseline.connection
        for entry in entries {
            if case .connection(let next) = entry.event { state = next }
            guard case .row(.removed, let key, let kind, let submission, _) = entry.event, kind != .approval else { continue }
            guard entry.t + limit.replaceMs <= endMs, baseline.coveredFromMs.map({ entry.t - limit.replaceMs >= $0 }) ?? true,
                  state == .live else { continue }
            let near = entries.filter { abs($0.t - entry.t) <= limit.replaceMs }
            if !near.contains(where: { isRedraw($0, key: key, submission: submission) || isReload($0) }) {
                marks.append(BlackBoxMark(kind: .rowVanished, at: entry.t, key: key))
            }
        }
        return marks
    }

    private static func isRedraw(_ entry: BlackBoxEntry, key: String, submission: String?) -> Bool {
        guard case .row(.drawn, let otherKey, _, let otherSubmission, _) = entry.event else { return false }
        return otherKey == key || (submission != nil && otherSubmission == submission)
    }

    private static func isReload(_ entry: BlackBoxEntry) -> Bool {
        guard case .page(let cause, _, _) = entry.event else { return false }
        return cause == .open || cause == .reconnect || cause == .resync
    }

    private struct Arrival {
        let at: Int
        let key: String?
        let kind: BlackBoxRowKind
        let text: MaskedText
    }

    private static func textTiming(_ entries: [BlackBoxEntry], _ endMs: Int, _ baseline: BlackBoxBaseline, _ limit: BlackBoxThresholds) -> [BlackBoxMark] {
        var marks: [BlackBoxMark] = []
        var visible = Dictionary(baseline.rows.map { ($0.key, $0.text) }, uniquingKeysWith: { _, last in last })
        var visibleKinds = Dictionary(baseline.rows.map { ($0.key, $0.kind) }, uniquingKeysWith: { _, last in last })
        var pending: [Arrival] = []
        for entry in entries {
            switch entry.event {
            case .server(let name, let key, let text?):
                guard let kind = textArrivals[name], text.length > 0 else { continue }
                let shown = visible.contains { visibleKinds[$0.key] == kind && $0.value.sameText(as: text) }
                if !shown { pending.append(Arrival(at: entry.t, key: key, kind: kind, text: text)) }
            case .row(.removed, let key, _, _, _):
                visible[key] = nil
                visibleKinds[key] = nil
            case .row(_, let key, let kind, _, let text?):
                visible[key] = text
                visibleKinds[key] = kind
                let drawn = pending.filter { $0.kind == kind && $0.text.sameText(as: text) }
                pending.removeAll { $0.kind == kind && $0.text.sameText(as: text) }
                for item in drawn where entry.t - item.at > limit.lateMs {
                    marks.append(BlackBoxMark(kind: .textDrawnLate, at: item.at, key: item.key, detailMs: entry.t - item.at))
                }
            default:
                continue
            }
        }
        for item in pending where item.at + limit.settleMs <= endMs {
            marks.append(BlackBoxMark(kind: .textNeverDrawn, at: item.at, key: item.key))
        }
        return marks
    }

    private static func sentTextChanges(_ entries: [BlackBoxEntry], _ baseline: BlackBoxBaseline) -> [BlackBoxMark] {
        var sent = Dictionary(baseline.sends.map { ($0.key, $0.text) }, uniquingKeysWith: { _, last in last })
        var marks: [BlackBoxMark] = []
        var reported: Set<String> = []
        for entry in entries {
            switch entry.event {
            case .send(let key, let text):
                sent[key] = text
            case .row(let change, let key, .user, let submission?, let text?) where change != .removed:
                guard let original = sent[submission], !original.sameText(as: text), reported.insert("\(submission)-\(text.length)").inserted else { continue }
                marks.append(BlackBoxMark(kind: .sentTextChanged, at: entry.t, key: key))
            default:
                continue
            }
        }
        return marks
    }

    private static func tapsWithoutFocus(
        _ entries: [BlackBoxEntry],
        _ endMs: Int,
        _ baseline: BlackBoxBaseline,
        _ limit: BlackBoxThresholds
    ) -> [BlackBoxMark] {
        var marks: [BlackBoxMark] = []
        var focused = baseline.focus
        for (index, entry) in entries.enumerated() {
            switch entry.event {
            case .focus(let input):
                focused = input
            case .tap(let input?):
                guard focused != input, entry.t + limit.focusMs <= endMs else { continue }
                let gained = entries[(index + 1)...].contains { later in
                    guard later.t - entry.t <= limit.focusMs, case .focus(let target) = later.event else { return false }
                    return target == input
                }
                if !gained { marks.append(BlackBoxMark(kind: .inputTapNoFocus, at: entry.t, key: input)) }
            default:
                continue
            }
        }
        return marks
    }
}
