import Foundation

public enum ChannelPlatform: String, Sendable, Hashable, CaseIterable, Decodable {
    case slack
    case discord
}

public enum ChannelReplyMode: String, Sendable, Hashable, CaseIterable, Decodable {
    case mention
    case free
}

public enum ChannelLevel: String, Sendable, Hashable, Decodable {
    case defaults
    case space
    case channel
    case builtin
}

public struct ChannelScopeWire: Sendable, Hashable, Decodable {
    public var level: ChannelLevel
    public var platform: ChannelPlatform
    public var spaceId: String?
    public var channelId: String?

    public init(level: ChannelLevel, platform: ChannelPlatform, spaceId: String? = nil, channelId: String? = nil) {
        self.level = level
        self.platform = platform
        self.spaceId = spaceId
        self.channelId = channelId
    }

    public static func defaults(_ platform: ChannelPlatform) -> ChannelScopeWire {
        ChannelScopeWire(level: .defaults, platform: platform)
    }

    public static func space(_ platform: ChannelPlatform, _ spaceId: String) -> ChannelScopeWire {
        ChannelScopeWire(level: .space, platform: platform, spaceId: spaceId)
    }

    public static func channel(_ platform: ChannelPlatform, _ spaceId: String, _ channelId: String) -> ChannelScopeWire {
        ChannelScopeWire(level: .channel, platform: platform, spaceId: spaceId, channelId: channelId)
    }

    public var wireParameters: [String: JSONValue] {
        var object: [String: JSONValue] = ["level": .string(level.rawValue), "platform": .string(platform.rawValue)]
        if let spaceId { object["space_id"] = .string(spaceId) }
        if let channelId { object["channel_id"] = .string(channelId) }
        return object
    }

    enum CodingKeys: String, CodingKey {
        case level, platform
        case spaceId = "space_id", channelId = "channel_id"
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        level = try container.decode(ChannelLevel.self, forKey: .level)
        platform = try container.decodeIfPresent(ChannelPlatform.self, forKey: .platform) ?? .slack
        spaceId = try container.decodeIfPresent(String.self, forKey: .spaceId)
        channelId = try container.decodeIfPresent(String.self, forKey: .channelId)
    }
}

public struct ChannelFieldsWire: Sendable, Hashable, Decodable {
    public var enabled: Bool?
    public var instructions: String?
    public var model: String?
    public var skills: [String]?
    public var mode: ChannelReplyMode?

    public init(
        enabled: Bool? = nil, instructions: String? = nil, model: String? = nil, skills: [String]? = nil, mode: ChannelReplyMode? = nil
    ) {
        self.enabled = enabled
        self.instructions = instructions
        self.model = model
        self.skills = skills
        self.mode = mode
    }

    enum CodingKeys: String, CodingKey { case enabled, instructions, model, skills, mode }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        enabled = try container.decodeIfPresent(Bool.self, forKey: .enabled)
        instructions = try container.decodeIfPresent(String.self, forKey: .instructions)
        model = try container.decodeIfPresent(String.self, forKey: .model)
        skills = try container.decodeIfPresent([String].self, forKey: .skills)
        mode = try? container.decodeIfPresent(ChannelReplyMode.self, forKey: .mode)
    }
}

public struct ChannelEffectiveWire: Sendable, Hashable, Decodable {
    public var values: ChannelFieldsWire
    public var sources: [String: ChannelScopeWire]

    public init(values: ChannelFieldsWire, sources: [String: ChannelScopeWire] = [:]) {
        self.values = values
        self.sources = sources
    }
}

public struct ChannelSettingsWire: Sendable, Hashable, Decodable {
    public var scope: ChannelScopeWire
    public var settings: ChannelFieldsWire
    public var effective: ChannelEffectiveWire
    public var revision: Int

    public init(scope: ChannelScopeWire, settings: ChannelFieldsWire, effective: ChannelEffectiveWire, revision: Int) {
        self.scope = scope
        self.settings = settings
        self.effective = effective
        self.revision = revision
    }
}

public struct ChannelWire: Sendable, Hashable, Decodable, Identifiable {
    public var id: String
    public var name: String
    public var kind: String
    public var enabled: Bool
    public var mode: ChannelReplyMode

    public init(id: String, name: String, kind: String = "text", enabled: Bool = true, mode: ChannelReplyMode = .mention) {
        self.id = id
        self.name = name
        self.kind = kind
        self.enabled = enabled
        self.mode = mode
    }

    enum CodingKeys: String, CodingKey { case id, name, kind, enabled, mode }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        id = try container.decode(String.self, forKey: .id)
        name = try container.decodeIfPresent(String.self, forKey: .name) ?? id
        kind = try container.decodeIfPresent(String.self, forKey: .kind) ?? "text"
        enabled = try container.decodeIfPresent(Bool.self, forKey: .enabled) ?? true
        mode = (try? container.decodeIfPresent(ChannelReplyMode.self, forKey: .mode)) ?? .mention
    }
}

public struct ChannelSpaceWire: Sendable, Hashable, Decodable, Identifiable {
    public var platform: ChannelPlatform
    public var spaceId: String
    public var name: String
    public var channels: [ChannelWire]

    public var id: String { "\(platform.rawValue):\(spaceId)" }

    public init(platform: ChannelPlatform, spaceId: String, name: String, channels: [ChannelWire]) {
        self.platform = platform
        self.spaceId = spaceId
        self.name = name
        self.channels = channels
    }

    enum CodingKeys: String, CodingKey {
        case platform, name, channels
        case spaceId = "space_id"
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        platform = try container.decode(ChannelPlatform.self, forKey: .platform)
        spaceId = try container.decode(String.self, forKey: .spaceId)
        name = try container.decodeIfPresent(String.self, forKey: .name) ?? spaceId
        channels = try container.decodeIfPresent([ChannelWire].self, forKey: .channels) ?? []
    }
}

public struct ChannelSpacesWire: Sendable, Hashable, Decodable {
    public var spaces: [ChannelSpaceWire]
    public var revision: Int

    public init(spaces: [ChannelSpaceWire], revision: Int = 0) {
        self.spaces = spaces
        self.revision = revision
    }

    enum CodingKeys: String, CodingKey { case spaces, revision }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        spaces = try container.decode([ChannelSpaceWire].self, forKey: .spaces)
        revision = try container.decodeIfPresent(Int.self, forKey: .revision) ?? 0
    }
}
