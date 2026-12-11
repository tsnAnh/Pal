import Foundation
import PalBotProfile
import PalProtocol
import PalSettings
import PalTransport
import Synchronization
import Testing

@testable import Pal

private final class Recorder: Sendable {
    private let sent = Mutex<[(method: String, params: [String: JSONValue])]>([])
    var calls: [(method: String, params: [String: JSONValue])] { sent.withLock { $0 } }

    func client(answer: @escaping @Sendable (String) throws -> JSONValue) -> GatewayChatInstallClient {
        let call: @Sendable (String, JSONValue?) async throws -> JSONValue = { [self] method, params in
            if case .object(let object)? = params { sent.withLock { $0.append((method, object)) } }
            return try answer(method)
        }
        return GatewayChatInstallClient(bot: "ada", call: call, vault: SettingsAPI(profile: "ada", call: { _, _ in .null }))
    }
}

@Suite("Messaging connections over the gateway")
struct ChatConnectionClientTests {
    private static let list: JSONValue = [
        "connections": [
            ["provider_id": "slack", "connected": true, "needs_reauth": false, "workspace_id": "T1", "workspace_name": "Acme", "send_grant": true],
            ["provider_id": "discord", "connected": false, "needs_reauth": false, "workspace_id": .null, "workspace_name": .null, "send_grant": false],
        ],
    ]

    @Test func statusAsksForTheBotAloneAndDecodesBothPlatforms() async throws {
        let recorder = Recorder()
        let connections = try await recorder.client { _ in Self.list }.connections()
        let call = try #require(recorder.calls.first)
        #expect(call.method == "chat.connection.status")
        #expect(call.params == ["profile": "ada"])
        #expect(connections.map(\.providerId) == ["slack", "discord"])
        #expect(connections[0].scope == ChatInstallScope(provider: "slack", workspace: "T1"))
        #expect(connections[1].scope == ChatInstallScope(provider: "discord", workspace: ""))
    }

    @Test func theGrantWriteSendsTheProviderAndTheSwitchAndReturnsTheGatewaysAnswer() async throws {
        let recorder = Recorder()
        let enabled = try await recorder.client { _ in ["provider_id": "slack", "enabled": false] }.setSendGrant(provider: "slack", enabled: true)
        let call = try #require(recorder.calls.first)
        #expect(call.method == "chat.send_grant.set")
        #expect(call.params["provider_id"] == "slack" && call.params["enabled"] == true && call.params["profile"] == "ada")
        #expect(!enabled)
    }

    @Test func aGatewayWithoutTheMethodReadsAsUnsupported() async {
        let recorder = Recorder()
        let client = recorder.client { _ in throw GatewayTransportError.rpc(RPCError(code: -32601, message: "unknown method")) }
        await #expect(throws: ChatInstallClientError.unsupported) { try await client.connections() }
        await #expect(throws: ChatInstallClientError.unsupported) { try await client.setSendGrant(provider: "slack", enabled: true) }
    }

    @Test func aMalformedAnswerIsADecodeFailureNotAnEmptyList() async {
        let recorder = Recorder()
        let client = recorder.client { _ in ["connections": "nope"] }
        await #expect(throws: ChatInstallClientError.self) { try await client.connections() }
    }

    @Test func theMessageLimitGoesOutAsMemberTurnsPerHour() async throws {
        let recorder = Recorder()
        let answer: JSONValue = [
            "policy": "workspace", "members": [], "include_restricted": false, "member_turns_per_hour": 50, "revision": 2,
        ]
        let client = recorder.client { _ in answer }
        let change = ChatAudienceChange(policy: .workspace, memberTurnsPerHour: 50, expectedRevision: 1)
        let wire = try await client.setAudience(ChatInstallScope(provider: "slack", workspace: ""), change)
        let params = try #require(recorder.calls.first).params
        #expect(params["member_turns_per_hour"] == 50 && params["workspace"] == "")
        #expect(wire.memberTurnsPerHour == 50)
    }
}
