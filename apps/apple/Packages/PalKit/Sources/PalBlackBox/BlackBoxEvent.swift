import Foundation

public enum BlackBoxRowKind: String, Sendable, Codable, Equatable {
    case user, assistant, clarify, clarifyAnswered, approval
}

public enum BlackBoxRowChange: String, Sendable, Codable, Equatable {
    case drawn, changed, removed
}

public enum BlackBoxConnectionState: String, Sendable, Codable, Equatable {
    case live, attaching, resyncing, detached
}

public enum BlackBoxPageCause: String, Sendable, Codable, Equatable {
    case open, reconnect, resync, refresh, older
}

public enum BlackBoxEvent: Sendable, Equatable, Codable {
    case server(name: String, key: String?, text: MaskedText?)
    case send(key: String, text: MaskedText)
    case connection(state: BlackBoxConnectionState)
    case page(cause: BlackBoxPageCause, rows: Int, trace: String?)
    case row(change: BlackBoxRowChange, key: String, kind: BlackBoxRowKind, submission: String?, text: MaskedText?)
    case tap(input: String?)
    case focus(input: String?)
    case fault(trace: String, reason: String)
}

public struct BlackBoxEntry: Sendable, Equatable, Codable {
    public var t: Int
    public var event: BlackBoxEvent
    public var scope: String?

    public init(t: Int, event: BlackBoxEvent, scope: String? = nil) {
        self.t = t
        self.event = event
        self.scope = scope
    }

    public static func == (lhs: BlackBoxEntry, rhs: BlackBoxEntry) -> Bool { lhs.t == rhs.t && lhs.event == rhs.event }

    private enum CodingKeys: String, CodingKey { case t, event }

    var encodedBytes: Int {
        let base = 48
        switch event {
        case .server(let name, let key, let text): return base + name.utf8.count + (key?.utf8.count ?? 0) + (text == nil ? 0 : 20)
        case .send(let key, _): return base + key.utf8.count + 20
        case .connection: return base
        case .page(_, _, let trace): return base + 24 + (trace?.utf8.count ?? 0)
        case .row(_, let key, _, let submission, let text):
            return base + key.utf8.count + (submission?.utf8.count ?? 0) + 24 + (text == nil ? 0 : 20)
        case .tap(let input), .focus(let input): return base + (input?.utf8.count ?? 0)
        case .fault(let trace, let reason): return base + trace.utf8.count + reason.utf8.count
        }
    }

    var plainBytes: Int {
        switch event {
        case .server(_, _, let text), .row(_, _, _, _, let text): return text?.plain?.utf8.count ?? 0
        case .send(_, let text): return text.plain?.utf8.count ?? 0
        default: return 0
        }
    }
}
