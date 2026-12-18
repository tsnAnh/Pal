import Foundation
import PalBotProfile
import PalProtocol
import PalSettings
import Synchronization
import Testing

@testable import Pal

private struct Sent: Sendable {
    let method: String
    let params: [String: JSONValue]
}

private final class Wire: Sendable {
    private let sent = Mutex<[Sent]>([])

    var calls: [Sent] { sent.withLock { $0 } }

    static let answer: JSONValue = [
        "policy": "listed", "members": [["id": "1", "name": ""]], "include_restricted": false, "member_turns_per_hour": 30, "revision": 5,
        "owner_id": "1", "role_ids": [], "channel_ids": [], "require_mention": true, "pending": [], "adapter": ["state": "online"],
    ]

    static let names: ChatAudienceNamesWire = ChatAudienceNamesWire(roles: ["7": "Moderators"], channels: ["9": "general"])

    var client: GatewayChatInstallClient {
        let call: @Sendable (String, JSONValue?) async throws -> JSONValue = { [self] method, params in
            guard case .object(let object)? = params else { throw ChatInstallClientError.unsupported }
            sent.withLock { $0.append(Sent(method: method, params: object)) }
            if method == "chat.audience.names" { return ["roles": ["7": "Moderators"], "channels": ["9": "general"]] }
            return Self.answer
        }
        return GatewayChatInstallClient(bot: "ada", call: call, vault: SettingsAPI(profile: "ada", call: { _, _ in .null }))
    }
}

@Suite("Discord access over the gateway")
struct ChatAudienceClientTests {
    private let scope = ChatInstallScope(provider: "discord", workspace: "222")

    @Test func readingTheAudienceCallsGetForTheDiscordInstall() async throws {
        let wire = Wire()
        let audience = try await wire.client.audience(scope)
        let call = try #require(wire.calls.first)
        #expect(call.method == "chat.audience.get")
        #expect(call.params["profile"] == "ada" && call.params["provider_id"] == "discord" && call.params["workspace"] == "222")
        #expect(audience.ownerId == "1" && audience.requireMention == true && audience.adapter?.state == .online)
    }

    @Test func aChangeSendsOnlyTheFieldsItChangesAndTheRevisionItWasMadeOn() async throws {
        let wire = Wire()
        let change = ChatAudienceChange(policy: .listed, roleIds: ["7"], expectedRevision: 4)
        _ = try await wire.client.setAudience(scope, change)
        let call = try #require(wire.calls.first)
        #expect(call.method == "chat.audience.set")
        #expect(call.params["policy"] == "listed" && call.params["expected_revision"] == 4)
        #expect(call.params["role_ids"] == ["7"])
        #expect(call.params["members"] == nil && call.params["channel_ids"] == nil && call.params["require_mention"] == nil)
    }

    @Test func fullAccessGoesOutOnlyWhenSet() async throws {
        let wire = Wire()
        _ = try await wire.client.setAudience(scope, ChatAudienceChange(policy: .listed, expectedRevision: 1))
        _ = try await wire.client.setAudience(scope, ChatAudienceChange(policy: .listed, fullAccess: ["2", "3"], expectedRevision: 2))
        _ = try await wire.client.setAudience(scope, ChatAudienceChange(policy: .listed, fullAccess: [], expectedRevision: 3))
        let calls = wire.calls
        #expect(calls[0].params["full_access"] == nil)
        #expect(calls[1].params["full_access"] == ["2", "3"])
        #expect(calls[2].params["full_access"] == [])
    }

    @Test func peopleChannelsAndMentionGoOutUnderTheirOwnNames() async throws {
        let wire = Wire()
        let change = ChatAudienceChange(policy: .listed, members: ["2"], channelIds: ["9"], requireMention: false, expectedRevision: 5)
        _ = try await wire.client.setAudience(scope, change)
        let params = try #require(wire.calls.first).params
        #expect(params["members"] == ["2"] && params["channel_ids"] == ["9"] && params["require_mention"] == false)
    }

    @Test func namesAreReadForTheDiscordInstallWithNoOtherParams() async throws {
        let wire = Wire()
        let names = try await wire.client.audienceNames(scope)
        let call = try #require(wire.calls.first)
        #expect(call.method == "chat.audience.names")
        #expect(call.params["profile"] == "ada" && call.params["provider_id"] == "discord" && call.params["workspace"] == "222")
        #expect(call.params.count == 3)
        #expect(names == Wire.names)
    }

    @Test func approveAndDismissCallTheirOwnMethods() async throws {
        let wire = Wire()
        _ = try await wire.client.approve(scope, userId: "3", expectedRevision: 5)
        _ = try await wire.client.dismiss(scope, userId: "3")
        let calls = wire.calls
        #expect(calls.map(\.method) == ["chat.audience.approve", "chat.audience.dismiss"])
        #expect(calls[0].params["user_id"] == "3" && calls[0].params["expected_revision"] == 5)
        #expect(calls[1].params["user_id"] == "3" && calls[1].params["expected_revision"] == nil)
    }
}
