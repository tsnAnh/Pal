import Foundation

public struct BlackBoxBaseline: Sendable, Equatable, Codable {
    public struct Row: Sendable, Equatable, Codable {
        public var key: String
        public var kind: BlackBoxRowKind
        public var text: MaskedText
    }

    public struct Send: Sendable, Equatable, Codable {
        public var key: String
        public var text: MaskedText
    }

    public static let maxRows = 64
    public static let maxSends = 32

    public var coveredFromMs: Int?
    public var connection = BlackBoxConnectionState.live
    public var focus: String?
    public var rows: [Row] = []
    public var sends: [Send] = []

    public init() {}

    mutating func fold(_ entry: BlackBoxEntry) {
        coveredFromMs = entry.t
        switch entry.event {
        case .connection(let state):
            connection = state
        case .focus(let input):
            focus = input
        case .row(.removed, let key, _, _, _):
            rows.removeAll { $0.key == key }
        case .row(_, let key, let kind, _, let text?):
            rows.removeAll { $0.key == key }
            rows.append(Row(key: key, kind: kind, text: text))
            if rows.count > Self.maxRows { rows.removeFirst(rows.count - Self.maxRows) }
        case .send(let key, let text):
            sends.removeAll { $0.key == key }
            sends.append(Send(key: key, text: text))
            if sends.count > Self.maxSends { sends.removeFirst(sends.count - Self.maxSends) }
        default:
            break
        }
    }

    var encodedBytes: Int {
        96 + rows.reduce(0) { $0 + 64 + $1.key.utf8.count } + sends.reduce(0) { $0 + 48 + $1.key.utf8.count }
    }

    var plainBytes: Int {
        rows.reduce(0) { $0 + ($1.text.plain?.utf8.count ?? 0) } + sends.reduce(0) { $0 + ($1.text.plain?.utf8.count ?? 0) }
    }
}
