import Foundation

public struct ChatAudienceMemberWire: Decodable, Sendable, Hashable, Identifiable {
    public var id: String
    public var name: String

    public init(id: String, name: String) {
        self.id = id
        self.name = name
    }
}

public struct ChatPendingAccessWire: Decodable, Sendable, Hashable, Identifiable {
    public var userId: String
    public var displayName: String
    public var firstSeenAt: Double
    public var channelId: String

    public var id: String { userId }

    public init(userId: String, displayName: String, firstSeenAt: Double = 0, channelId: String = "") {
        self.userId = userId
        self.displayName = displayName
        self.firstSeenAt = firstSeenAt
        self.channelId = channelId
    }

    enum CodingKeys: String, CodingKey {
        case userId = "user_id", displayName = "display_name", firstSeenAt = "first_seen_at", channelId = "channel_id"
    }
}

public struct ChatAudienceNamesWire: Decodable, Sendable, Hashable {
    public var roles: [String: String]
    public var channels: [String: String]

    public static let none = ChatAudienceNamesWire(roles: [:], channels: [:])

    public init(roles: [String: String], channels: [String: String]) {
        self.roles = roles
        self.channels = channels
    }
}

public struct ChatAudienceWire: Decodable, Sendable, Hashable {
    public var policy: ChatAudiencePolicy
    public var members: [ChatAudienceMemberWire]
    public var includeRestricted: Bool
    public var memberTurnsPerHour: Int
    public var fullAccess: [String]
    public var revision: Int
    public var ownerId: String?
    public var roleIds: [String]?
    public var channelIds: [String]?
    public var requireMention: Bool?
    public var pending: [ChatPendingAccessWire]?
    public var adapter: ChatAdapterStatusWire?
    public var threads: [ChatDiscordThreadWire]?

    public init(
        policy: ChatAudiencePolicy, members: [ChatAudienceMemberWire], includeRestricted: Bool, memberTurnsPerHour: Int, fullAccess: [String] = [],
        revision: Int,
        ownerId: String? = nil, roleIds: [String]? = nil, channelIds: [String]? = nil, requireMention: Bool? = nil,
        pending: [ChatPendingAccessWire]? = nil, adapter: ChatAdapterStatusWire? = nil, threads: [ChatDiscordThreadWire]? = nil
    ) {
        self.policy = policy
        self.members = members
        self.includeRestricted = includeRestricted
        self.memberTurnsPerHour = memberTurnsPerHour
        self.fullAccess = fullAccess
        self.revision = revision
        self.ownerId = ownerId
        self.roleIds = roleIds
        self.channelIds = channelIds
        self.requireMention = requireMention
        self.pending = pending
        self.adapter = adapter
        self.threads = threads
    }

    enum CodingKeys: String, CodingKey {
        case policy, members, revision, pending, adapter, threads
        case includeRestricted = "include_restricted", memberTurnsPerHour = "member_turns_per_hour"
        case ownerId = "owner_id", roleIds = "role_ids", channelIds = "channel_ids", requireMention = "require_mention"
        case fullAccess = "full_access"
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        policy = try container.decode(ChatAudiencePolicy.self, forKey: .policy)
        members = try container.decode([ChatAudienceMemberWire].self, forKey: .members)
        includeRestricted = try container.decode(Bool.self, forKey: .includeRestricted)
        memberTurnsPerHour = try container.decode(Int.self, forKey: .memberTurnsPerHour)
        fullAccess = try container.decodeIfPresent([String].self, forKey: .fullAccess) ?? []
        revision = try container.decode(Int.self, forKey: .revision)
        ownerId = try container.decodeIfPresent(String.self, forKey: .ownerId)
        roleIds = try container.decodeIfPresent([String].self, forKey: .roleIds)
        channelIds = try container.decodeIfPresent([String].self, forKey: .channelIds)
        requireMention = try container.decodeIfPresent(Bool.self, forKey: .requireMention)
        pending = try container.decodeIfPresent([ChatPendingAccessWire].self, forKey: .pending)
        adapter = try container.decodeIfPresent(ChatAdapterStatusWire.self, forKey: .adapter)
        threads = try container.decodeIfPresent([ChatDiscordThreadWire].self, forKey: .threads)
    }
}

public struct ChatPersonWire: Decodable, Sendable, Hashable, Identifiable {
    public var id: String
    public var name: String
    public var displayName: String
    public var isRestricted: Bool

    public init(id: String, name: String, displayName: String = "", isRestricted: Bool = false) {
        self.id = id
        self.name = name
        self.displayName = displayName
        self.isRestricted = isRestricted
    }

    public var shownName: String { displayName.isEmpty ? name : displayName }

    enum CodingKeys: String, CodingKey {
        case id, name
        case displayName = "display_name", isRestricted = "is_restricted"
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        id = try container.decode(String.self, forKey: .id)
        name = try container.decode(String.self, forKey: .name)
        displayName = try container.decodeIfPresent(String.self, forKey: .displayName) ?? ""
        isRestricted = try container.decodeIfPresent(Bool.self, forKey: .isRestricted) ?? false
    }
}

public struct ChatPeoplePageWire: Decodable, Sendable, Hashable {
    public var people: [ChatPersonWire]
    public var nextCursor: String?

    public init(people: [ChatPersonWire], nextCursor: String?) {
        self.people = people
        self.nextCursor = nextCursor
    }

    enum CodingKeys: String, CodingKey {
        case people
        case nextCursor = "next_cursor"
    }
}

public struct ChatReportDestinationWire: Decodable, Sendable, Hashable {
    public var kind: ChatReportDestinationKind
    public var spaceId: String?
    public var name: String

    public init(kind: ChatReportDestinationKind, spaceId: String? = nil, name: String = "") {
        self.kind = kind
        self.spaceId = spaceId
        self.name = name
    }

    public static let ownerDirectMessages = ChatReportDestinationWire(kind: .ownerDirectMessages)

    public static func space(id: String, name: String) -> ChatReportDestinationWire {
        ChatReportDestinationWire(kind: .space, spaceId: id, name: name)
    }

    enum CodingKeys: String, CodingKey {
        case kind, name
        case spaceId = "space_id"
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        kind = try container.decode(ChatReportDestinationKind.self, forKey: .kind)
        spaceId = try container.decodeIfPresent(String.self, forKey: .spaceId)
        name = try container.decodeIfPresent(String.self, forKey: .name) ?? ""
    }
}

public struct ChatReportResult: Decodable, Sendable, Hashable {
    public var destination: ChatReportDestinationWire
}

public struct ChatSpaceLeaveResult: Decodable, Sendable, Hashable {
    public var outcome: ChatSpaceLeaveOutcome
}

public struct ChatDeskPersonWire: Decodable, Sendable, Hashable {
    public var id: String
    public var name: String

    public init(id: String, name: String = "") {
        self.id = id
        self.name = name
    }

    enum CodingKeys: String, CodingKey { case id, name }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        id = try container.decode(String.self, forKey: .id)
        name = try container.decodeIfPresent(String.self, forKey: .name) ?? ""
    }
}

public struct ChatDeskPlaceWire: Decodable, Sendable, Hashable {
    public var conversationId: String
    public var threadTs: String?
    public var label: String

    public init(conversationId: String = "", threadTs: String? = nil, label: String = "") {
        self.conversationId = conversationId
        self.threadTs = threadTs
        self.label = label
    }

    enum CodingKeys: String, CodingKey {
        case label
        case conversationId = "conversation_id", threadTs = "thread_ts"
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        conversationId = try container.decodeIfPresent(String.self, forKey: .conversationId) ?? ""
        threadTs = try container.decodeIfPresent(String.self, forKey: .threadTs)
        label = try container.decodeIfPresent(String.self, forKey: .label) ?? ""
    }
}

public struct ChatDeskRecipientWire: Decodable, Sendable, Hashable {
    public var userId: String?
    public var conversationId: String?
    public var direct: Bool

    public init(userId: String? = nil, conversationId: String? = nil, direct: Bool = false) {
        self.userId = userId
        self.conversationId = conversationId
        self.direct = direct
    }

    enum CodingKeys: String, CodingKey {
        case direct
        case userId = "user_id", conversationId = "conversation_id"
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        userId = try container.decodeIfPresent(String.self, forKey: .userId)
        conversationId = try container.decodeIfPresent(String.self, forKey: .conversationId)
        direct = try container.decodeIfPresent(Bool.self, forKey: .direct) ?? false
    }
}

public struct ChatDeskItemWire: Decodable, Sendable, Hashable, Identifiable {
    public var id: String
    public var kind: ChatDeskItemKind
    public var state: ChatDeskItemState
    public var revision: Int
    public var createdAt: Double
    public var expiresAt: Double
    public var requester: ChatDeskPersonWire?
    public var place: ChatDeskPlaceWire
    public var text: String
    public var why: String?
    public var recipient: ChatDeskRecipientWire?
    public var offersAlways: Bool?

    public init(
        id: String, kind: ChatDeskItemKind, state: ChatDeskItemState, revision: Int, createdAt: Double, expiresAt: Double,
        requester: ChatDeskPersonWire? = nil, place: ChatDeskPlaceWire = ChatDeskPlaceWire(), text: String, why: String? = nil,
        recipient: ChatDeskRecipientWire? = nil, offersAlways: Bool? = nil
    ) {
        self.id = id
        self.kind = kind
        self.state = state
        self.revision = revision
        self.createdAt = createdAt
        self.expiresAt = expiresAt
        self.requester = requester
        self.place = place
        self.text = text
        self.why = why
        self.recipient = recipient
        self.offersAlways = offersAlways
    }

    public var canAlwaysAllow: Bool { kind == .send && state == .open && offersAlways == true }

    public var isWaiting: Bool {
        switch state {
        case .open, .approved, .executing: true
        case .posting, .done, .declined, .expired, .cancelled, .failed, .unknown: false
        }
    }

    enum CodingKeys: String, CodingKey {
        case id, kind, state, revision, requester, text, why, recipient
        case createdAt = "created_at", expiresAt = "expires_at", place = "where", offersAlways = "offers_always"
    }
}

public struct ChatDeskListResult: Decodable, Sendable, Hashable {
    public var items: [ChatDeskItemWire]
}

public struct ChatDeskDecideResult: Decodable, Sendable, Hashable {
    public var item: ChatDeskItemWire
}

public struct ChatDeskChangedPayload: Decodable, Sendable, Hashable {
    public var item: ChatDeskItemWire
}
