import Foundation
import PalProtocol

actor ScriptedSlackGateway {
    static let connectedArgument = "-hermes-test-slack-connected"
    static let offlineArgument = "-hermes-test-slack-offline"

    static let shared: ScriptedSlackGateway? = {
        let arguments = ProcessInfo.processInfo.arguments
        if arguments.contains(connectedArgument) { return ScriptedSlackGateway(state: "connected") }
        if arguments.contains(offlineArgument) { return ScriptedSlackGateway(state: "disconnected") }
        return nil
    }()

    private var state: String?

    private init(state: String) {
        self.state = state
    }

    func answer(_ method: String) -> JSONValue? {
        switch method {
        case "messaging.slack.status": return status
        case "messaging.slack.disconnect":
            state = nil
            return status
        default: return nil
        }
    }

    func reload() -> Bool {
        state = "connected"
        return true
    }

    private var status: JSONValue {
        .object([
            "enabled": .bool(state != nil), "configured": .bool(state != nil), "gateway_running": .bool(true),
            "state": .string(state ?? "not_configured"),
        ])
    }
}
