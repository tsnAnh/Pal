import Foundation
import PalProtocol

public enum ChannelField: String, Sendable, Hashable, CaseIterable {
    case enabled
    case instructions
    case model
    case skills
    case mode
}

public enum ChannelEdit: Sendable, Equatable {
    case enabled(Bool?)
    case instructions(String?)
    case model(String?)
    case skills([String]?)
    case mode(ChannelReplyMode?)

    public var field: ChannelField {
        switch self {
        case .enabled: .enabled
        case .instructions: .instructions
        case .model: .model
        case .skills: .skills
        case .mode: .mode
        }
    }

    public static func backToDefault(_ field: ChannelField) -> ChannelEdit {
        switch field {
        case .enabled: .enabled(nil)
        case .instructions: .instructions(nil)
        case .model: .model(nil)
        case .skills: .skills(nil)
        case .mode: .mode(nil)
        }
    }

    public var wireValue: JSONValue {
        switch self {
        case .enabled(let value): value.map(JSONValue.bool) ?? .null
        case .instructions(let value): value.map(JSONValue.string) ?? .null
        case .model(let value): value.map(JSONValue.string) ?? .null
        case .skills(let value): value.map { JSONValue.array($0.map(JSONValue.string)) } ?? .null
        case .mode(let value): value.map { JSONValue.string($0.rawValue) } ?? .null
        }
    }
}

public protocol ChannelSettingsClient: Sendable {
    func spaces() async throws -> ChannelSpacesWire
    func settings(_ scope: ChannelScopeWire) async throws -> ChannelSettingsWire
    func set(_ scope: ChannelScopeWire, _ edit: ChannelEdit, expectedRevision: Int?) async throws -> ChannelSettingsWire
}
