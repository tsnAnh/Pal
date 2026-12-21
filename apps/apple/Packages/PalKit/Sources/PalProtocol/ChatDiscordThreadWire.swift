import Foundation

public struct ChatDiscordThreadOutputsWire: Decodable, Sendable, Hashable {
    public var toolProgress: Bool
    public var interim: Bool
    public var status: Bool
    public var warnings: Bool

    public init(toolProgress: Bool, interim: Bool, status: Bool, warnings: Bool) {
        self.toolProgress = toolProgress
        self.interim = interim
        self.status = status
        self.warnings = warnings
    }

    enum CodingKeys: String, CodingKey {
        case interim, status, warnings
        case toolProgress = "tool_progress"
    }

    public var jsonValue: JSONValue {
        .object(["tool_progress": .bool(toolProgress), "interim": .bool(interim), "status": .bool(status), "warnings": .bool(warnings)])
    }
}

public struct ChatDiscordThreadWire: Decodable, Sendable, Hashable, Identifiable {
    public var threadId: String
    public var parentId: String
    public var guildId: String
    public var name: String
    public var parentName: String
    public var replies: Bool
    public var requireMention: Bool
    public var audience: ChatDiscordThreadAudience
    public var outputs: ChatDiscordThreadOutputsWire

    public var id: String { threadId }

    public init(
        threadId: String, parentId: String, guildId: String, name: String, parentName: String, replies: Bool, requireMention: Bool,
        audience: ChatDiscordThreadAudience, outputs: ChatDiscordThreadOutputsWire
    ) {
        self.threadId = threadId
        self.parentId = parentId
        self.guildId = guildId
        self.name = name
        self.parentName = parentName
        self.replies = replies
        self.requireMention = requireMention
        self.audience = audience
        self.outputs = outputs
    }

    enum CodingKeys: String, CodingKey {
        case name, replies, audience, outputs
        case threadId = "thread_id", parentId = "parent_id", guildId = "guild_id", parentName = "parent_name"
        case requireMention = "require_mention"
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        threadId = try container.decode(String.self, forKey: .threadId)
        parentId = try container.decode(String.self, forKey: .parentId)
        guildId = try container.decode(String.self, forKey: .guildId)
        name = try container.decodeIfPresent(String.self, forKey: .name) ?? ""
        parentName = try container.decodeIfPresent(String.self, forKey: .parentName) ?? ""
        replies = try container.decode(Bool.self, forKey: .replies)
        requireMention = try container.decode(Bool.self, forKey: .requireMention)
        audience = try container.decode(ChatDiscordThreadAudience.self, forKey: .audience)
        outputs = try container.decode(ChatDiscordThreadOutputsWire.self, forKey: .outputs)
    }

    public var jsonValue: JSONValue {
        .object([
            "thread_id": .string(threadId), "parent_id": .string(parentId), "guild_id": .string(guildId), "name": .string(name),
            "parent_name": .string(parentName), "replies": .bool(replies), "require_mention": .bool(requireMention),
            "audience": .string(audience.rawValue), "outputs": outputs.jsonValue,
        ])
    }
}
