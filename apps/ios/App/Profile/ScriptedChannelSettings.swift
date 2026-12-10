import Foundation
import PalBotProfile
import PalProtocol

actor ScriptedChannelSettings: ChannelSettingsClient {
    static let shared = ScriptedChannelSettings()

    private var stored: [ChannelScopeWire: ChannelFieldsWire] = [
        .defaults(.slack): ChannelFieldsWire(model: "Opus"),
        .channel(.slack, "T1", "C1"): ChannelFieldsWire(instructions: "Reply in short sentences.", mode: .free),
    ]
    private var revision = 1

    private let catalog = [
        ChannelSpaceWire(
            platform: .slack, spaceId: "T1", name: "Acme Design",
            channels: [
                ChannelWire(id: "C1", name: "design-review"), ChannelWire(id: "C2", name: "general"),
                ChannelWire(id: "C3", name: "random", enabled: false),
            ]
        ),
        ChannelSpaceWire(
            platform: .discord, spaceId: "G1", name: "Pal Server",
            channels: [ChannelWire(id: "D1", name: "chat"), ChannelWire(id: "D2", name: "announcements", enabled: false)]
        ),
    ]

    func spaces() async throws -> ChannelSpacesWire {
        ChannelSpacesWire(
            spaces: catalog.map { space in
                var copy = space
                copy.channels = space.channels.map { channel in
                    let values = read(.channel(space.platform, space.spaceId, channel.id)).effective.values
                    return ChannelWire(
                        id: channel.id, name: channel.name, kind: channel.kind, enabled: values.enabled ?? true,
                        mode: values.mode ?? .mention
                    )
                }
                return copy
            },
            revision: revision
        )
    }

    func settings(_ scope: ChannelScopeWire) async throws -> ChannelSettingsWire { read(scope) }

    func set(_ scope: ChannelScopeWire, _ edit: ChannelEdit, expectedRevision: Int?) async throws -> ChannelSettingsWire {
        if let expectedRevision, expectedRevision != revision { throw ChatInstallClientError.staleRevision }
        var fields = stored[scope] ?? ChannelFieldsWire()
        switch edit {
        case .enabled(let value): fields.enabled = value
        case .instructions(let value): fields.instructions = value
        case .model(let value): fields.model = value
        case .skills(let value): fields.skills = value
        case .mode(let value): fields.mode = value
        }
        stored[scope] = fields
        revision += 1
        return read(scope)
    }

    private func chain(_ scope: ChannelScopeWire) -> [ChannelScopeWire] {
        switch scope.level {
        case .channel:
            [scope, .space(scope.platform, scope.spaceId ?? ""), .defaults(scope.platform)]
        case .space:
            [scope, .defaults(scope.platform)]
        case .defaults, .builtin:
            [.defaults(scope.platform)]
        }
    }

    private func read(_ scope: ChannelScopeWire) -> ChannelSettingsWire {
        var values = ChannelFieldsWire(enabled: true, instructions: "", model: "", skills: [], mode: .mention)
        var sources: [String: ChannelScopeWire] = [:]
        for field in ChannelField.allCases { sources[field.rawValue] = ChannelScopeWire(level: .builtin, platform: scope.platform) }
        for level in chain(scope).reversed() {
            guard let own = stored[level] else { continue }
            if let value = own.enabled { values.enabled = value; sources["enabled"] = level }
            if let value = own.instructions { values.instructions = value; sources["instructions"] = level }
            if let value = own.model { values.model = value; sources["model"] = level }
            if let value = own.skills { values.skills = value; sources["skills"] = level }
            if let value = own.mode { values.mode = value; sources["mode"] = level }
        }
        return ChannelSettingsWire(
            scope: scope, settings: stored[scope] ?? ChannelFieldsWire(),
            effective: ChannelEffectiveWire(values: values, sources: sources), revision: revision
        )
    }
}
