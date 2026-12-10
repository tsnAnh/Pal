import Foundation
import PalBotProfile
import PalProtocol

actor ScriptedConnections: ChatConnectionClient {
    static let shared = ScriptedConnections()
    static let bothArgument = "-hermes-test-connections-both"
    static let oneArgument = "-hermes-test-connections-one"
    static let failArgument = "-hermes-test-connections-fail"
    static let unsupportedArgument = "-hermes-test-connections-unsupported"
    static let grantOnArgument = "-hermes-test-send-grant-on"
    static let grantFailArgument = "-hermes-test-send-grant-fail"
    static let slackName = "Acme Design"
    static let discordName = "Pal Server"

    private var grants: [String: Bool]
    private let arguments = ProcessInfo.processInfo.arguments

    private init() {
        let on = ProcessInfo.processInfo.arguments.contains(Self.grantOnArgument)
        grants = ["slack": on, "discord": on]
    }

    func connections() async throws -> [ChatConnectionWire] {
        if arguments.contains(Self.unsupportedArgument) { throw ChatInstallClientError.unsupported }
        if arguments.contains(Self.failArgument) { throw ChatInstallClientError.offline }
        return [try await slack(), discord()]
    }

    func setSendGrant(provider: String, enabled: Bool) async throws -> Bool {
        if arguments.contains(Self.grantFailArgument) { throw ChatInstallClientError.failed(.gateway) }
        grants[provider] = enabled
        return enabled
    }

    private func slack() async throws -> ChatConnectionWire {
        let installed = arguments.contains(Self.bothArgument) || arguments.contains(Self.oneArgument)
        let status = try await ScriptedChatInstallGateway.shared.status(ChatInstallScope(provider: "slack", workspace: ""))
        let live = installed || status.state.step == .ready
        return ChatConnectionWire(
            providerId: "slack", connected: live, workspaceId: live ? "T-scripted" : nil,
            workspaceName: live ? status.installation?.workspaceName ?? Self.slackName : nil, sendGrant: grants["slack"] ?? false
        )
    }

    private func discord() -> ChatConnectionWire {
        let live = arguments.contains(Self.bothArgument) || arguments.contains(ScriptedDiscordSetup.connectedArgument)
        return ChatConnectionWire(
            providerId: "discord", connected: live, workspaceId: live ? "222" : nil, workspaceName: live ? Self.discordName : nil,
            sendGrant: grants["discord"] ?? false
        )
    }
}
