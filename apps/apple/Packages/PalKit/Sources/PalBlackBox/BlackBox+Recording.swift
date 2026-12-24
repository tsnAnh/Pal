import Foundation

extension BlackBoxRecording {
    public func server(name: String, key: String? = nil, text: String? = nil) {
        guard BlackBox.serverEvents.contains(name) else { return }
        record(.server(name: name, key: key.map(BlackBox.identifier), text: masked(text, for: name)))
    }

    public func send(key: String, text: String) {
        record(.send(key: BlackBox.identifier(key), text: mask(text)))
    }

    public func connection(_ state: BlackBoxConnectionState) {
        record(.connection(state: state))
    }

    public func page(_ cause: BlackBoxPageCause, rows: Int, trace: String? = nil) {
        record(.page(cause: cause, rows: rows, trace: trace.map(BlackBox.identifier)))
    }

    public func row(_ change: BlackBoxRowChange, key: String, kind: BlackBoxRowKind, submission: String? = nil, text: String? = nil) {
        record(.row(
            change: change, key: BlackBox.identifier(key), kind: kind, submission: submission.map(BlackBox.identifier),
            text: text.map(mask)
        ))
    }

    public func tap(input: String?) {
        record(.tap(input: input.map(BlackBox.identifier)))
    }

    public func focus(input: String?) {
        record(.focus(input: input.map(BlackBox.identifier)))
    }

    public func fault(trace: String, reason: String) {
        record(.fault(trace: BlackBox.identifier(trace), reason: BlackBox.identifier(reason)))
    }

    private func masked(_ text: String?, for name: String) -> MaskedText? {
        guard let text, BlackBoxMarks.textArrivals[name] != nil else { return nil }
        let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty, trimmed != BlackBox.silentReply else { return nil }
        return mask(trimmed)
    }

    private func mask(_ text: String) -> MaskedText {
        MaskedText(text.trimmingCharacters(in: .whitespacesAndNewlines), plainLimit: limits.maxPlainCharacters)
    }
}

extension BlackBox {
    static func identifier(_ raw: String) -> String {
        String(raw.unicodeScalars.prefix(identifierLimit).map { scalar in
            scalar.isASCII && (scalar.properties.isAlphabetic || ("0"..."9").contains(scalar) || ":_.-".unicodeScalars.contains(scalar))
                ? Character(scalar) : "_"
        })
    }
}
