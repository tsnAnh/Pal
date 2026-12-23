import PalBlackBox
import PalProtocol

extension ChatSession {
    func noteConnection(_ phase: ChatPhase) {
        let state: BlackBoxConnectionState = switch phase {
        case .detached: .detached
        case .attaching: .attaching
        case .live: .live
        case .resyncing: .resyncing
        }
        guard state != recordedConnection else { return }
        recordedConnection = state
        blackBox?.connection(state)
    }

    func noteServer(_ event: GatewayEvent, _ decoded: SessionEvent) {
        blackBox?.server(name: event.type, key: event.seq.map { "seq:\($0)" }, text: Self.arrivedText(decoded))
    }

    static func arrivedText(_ event: SessionEvent) -> String? {
        switch event {
        case .messageInterim(let message): message.text
        case .messageComplete(let message): message.text
        case .inputAbsorbed(let message): message.displayKind != "hidden" && InboundKind.classify(text: message.text, of: message).isPerson ? message.text : nil
        default: nil
        }
    }
}
