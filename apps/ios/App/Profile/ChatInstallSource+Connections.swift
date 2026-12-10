import Foundation
import PalBotProfile
import PalProtocol

extension GatewayChatInstallClient: ChatConnectionClient {
    func connections() async throws -> [ChatConnectionWire] {
        try decode(ChatConnectionListResult.self, await perform("chat.connection.status", nil), "chat.connection.status").connections
    }

    func setSendGrant(provider: String, enabled: Bool) async throws -> Bool {
        let extra: [String: JSONValue] = ["provider_id": .string(provider), "enabled": .bool(enabled)]
        return try decode(ChatSendGrantResult.self, await perform("chat.send_grant.set", nil, extra), "chat.send_grant.set").enabled
    }
}
