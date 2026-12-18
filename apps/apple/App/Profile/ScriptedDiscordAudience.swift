import Foundation
import PalBotProfile
import PalProtocol

actor ScriptedDiscordAudience {
    static let shared = ScriptedDiscordAudience()
    static let ownerID = "100000000000000001"
    static let strangers: [ChatPendingAccessWire] = [
        ChatPendingAccessWire(userId: "300000000000000001", displayName: "Ada Stranger", firstSeenAt: 1_700_000_000, channelId: "900"),
        ChatPendingAccessWire(userId: "300000000000000002", displayName: "Ben Stranger", firstSeenAt: 1_700_000_100, channelId: "900"),
    ]

    static let names = ChatAudienceNamesWire(
        roles: ["200000000000000002": "Moderators"], channels: ["200000000000000003": "general"]
    )

    private var people: [String] = []
    private var roles: [String] = []
    private var channels: [String] = []
    private var requireMention = true
    private var pending = ScriptedDiscordAudience.strangers
    private var revision = 0
    private(set) var revoked = false

    func wire() -> ChatAudienceWire {
        ChatAudienceWire(
            policy: people.isEmpty && roles.isEmpty && channels.isEmpty ? .ownerOnly : .listed,
            members: ([Self.ownerID] + people).map { ChatAudienceMemberWire(id: $0, name: "") },
            includeRestricted: false, memberTurnsPerHour: 30, revision: revision,
            ownerId: Self.ownerID, roleIds: roles, channelIds: channels, requireMention: requireMention, pending: pending,
            adapter: ChatAdapterStatusWire(state: .online)
        )
    }

    func set(_ change: ChatAudienceChange) throws -> ChatAudienceWire {
        guard change.expectedRevision == revision else { throw ChatInstallClientError.staleRevision }
        if let members = change.members { people = members.filter { $0 != Self.ownerID } }
        if let roleIds = change.roleIds { roles = roleIds }
        if let channelIds = change.channelIds { channels = channelIds }
        if let requireMention = change.requireMention { self.requireMention = requireMention }
        return bump()
    }

    func approve(_ userID: String, expectedRevision: Int) throws -> ChatAudienceWire {
        guard expectedRevision == revision else { throw ChatInstallClientError.staleRevision }
        guard pending.contains(where: { $0.userId == userID }) else { throw ChatInstallClientError.failed(.gateway) }
        pending.removeAll { $0.userId == userID }
        people.append(userID)
        return bump()
    }

    func dismiss(_ userID: String) throws -> ChatAudienceWire {
        guard pending.contains(where: { $0.userId == userID }) else { throw ChatInstallClientError.failed(.gateway) }
        pending.removeAll { $0.userId == userID }
        return bump()
    }

    func revoke() { revoked = true }

    private func bump() -> ChatAudienceWire {
        revision += 1
        return wire()
    }
}
