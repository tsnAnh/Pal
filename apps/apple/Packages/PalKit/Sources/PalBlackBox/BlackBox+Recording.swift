import Foundation

extension BlackBox {
    public func server(name: String, key: String? = nil, text: String? = nil) {
        guard Self.serverEvents.contains(name) else { return }
        record(.server(name: name, key: key.map(Self.identifier), text: masked(text, for: name)))
    }

    public func send(key: String, text: String) {
        record(.send(key: Self.identifier(key), text: MaskedText(text, plainLimit: limits.maxPlainCharacters)))
    }

    public func connection(_ state: BlackBoxConnectionState) {
        record(.connection(state: state))
    }

    public func page(_ cause: BlackBoxPageCause, rows: Int, trace: String? = nil) {
        record(.page(cause: cause, rows: rows, trace: trace.map(Self.identifier)))
    }

    public func row(_ change: BlackBoxRowChange, key: String, kind: BlackBoxRowKind, submission: String? = nil, text: String? = nil) {
        record(.row(
            change: change, key: Self.identifier(key), kind: kind, submission: submission.map(Self.identifier),
            text: text.map { MaskedText($0, plainLimit: limits.maxPlainCharacters) }
        ))
    }

    public func tap(input: String?) {
        record(.tap(input: input.map(Self.identifier)))
    }

    public func focus(input: String?) {
        record(.focus(input: input.map(Self.identifier)))
    }

    public func fault(trace: String, reason: String) {
        record(.fault(trace: Self.identifier(trace), reason: Self.identifier(reason)))
    }

    static func identifier(_ raw: String) -> String {
        String(raw.unicodeScalars.prefix(identifierLimit).map { scalar in
            scalar.isASCII && (scalar.properties.isAlphabetic || ("0"..."9").contains(scalar) || ":_.-".unicodeScalars.contains(scalar))
                ? Character(scalar) : "_"
        })
    }

    private func masked(_ text: String?, for name: String) -> MaskedText? {
        guard let text, BlackBoxMarks.textArrivals[name] != nil, !text.isEmpty,
              text.trimmingCharacters(in: .whitespacesAndNewlines) != Self.silentReply
        else { return nil }
        return MaskedText(text, plainLimit: limits.maxPlainCharacters)
    }
}
