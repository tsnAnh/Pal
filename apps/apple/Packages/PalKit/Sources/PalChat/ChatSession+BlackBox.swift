import PalBlackBox
import PalProtocol

extension ChatSession {
    var recorder: BlackBoxChannel? { watching ? blackBox?.scoped(to: profile) : nil }

    func noteConnection(_ phase: ChatPhase) {
        let state: BlackBoxConnectionState = switch phase {
        case .detached: .detached
        case .attaching: .attaching
        case .live: .live
        case .resyncing: .resyncing
        }
        guard watching, state != recordedConnection else { return }
        recordedConnection = state
        recorder?.connection(state)
    }

    func noteServer(_ event: GatewayEvent, _ decoded: SessionEvent) {
        recorder?.server(name: event.type, key: event.seq.map { "seq:\($0)" }, text: Self.arrivedText(decoded))
    }

    static func arrivedText(_ event: SessionEvent) -> String? {
        switch event {
        case .messageInterim(let message): BlackBoxText.assistant(message.text)
        case .messageComplete(let message): BlackBoxText.assistant(message.text)
        case .inputAbsorbed(let message): ownerText(of: message)
        default: nil
        }
    }

    private static func ownerText(of message: InputAbsorbed) -> String? {
        guard message.displayKind != "hidden", InboundKind.classify(text: message.text, of: message).isPerson else { return nil }
        if case .botMessage = InboundKind.classify(text: message.text, of: BotStampProbe()) { return nil }
        return BlackBoxText.owner(message.text)
    }
}

private struct BotStampProbe: InboundRowWire {
    var displayKind: String? = "internal_notification"
    var displayMetadata: JSONValue?
}
