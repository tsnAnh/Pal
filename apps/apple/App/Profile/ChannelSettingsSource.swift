import Foundation
import PalBotProfile
import PalProtocol
import PalSettings

enum ChannelSettingsSource {
    @MainActor
    static func make(botName: String, connection: ConnectionModel) -> any ChannelSettingsClient {
        if ProcessInfo.processInfo.arguments.contains(ChatInstallSource.scriptedArgument) {
            return ScriptedChannelSettings.shared
        }
        let call: @Sendable (String, JSONValue?) async throws -> JSONValue = { method, params in
            try await connection.rpc(method, params, timeout: ChatInstallTimeout.rpc(method))
        }
        return GatewayChatInstallClient(bot: botName, call: call, vault: SettingsAPI(profile: botName, call: call))
    }
}
