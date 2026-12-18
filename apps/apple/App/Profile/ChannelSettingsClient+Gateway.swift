import Foundation
import PalBotProfile
import PalProtocol

extension GatewayChatInstallClient: ChannelSettingsClient {
    func spaces() async throws -> ChannelSpacesWire {
        try decode(ChannelSpacesWire.self, await perform("chat.channels.spaces", nil), "chat.channels.spaces")
    }

    func settings(_ scope: ChannelScopeWire) async throws -> ChannelSettingsWire {
        try decode(ChannelSettingsWire.self, await perform("chat.channels.get", nil, scope.wireParameters), "chat.channels.get")
    }

    func set(_ scope: ChannelScopeWire, _ edit: ChannelEdit, expectedRevision: Int?) async throws -> ChannelSettingsWire {
        var extra = scope.wireParameters
        extra["changes"] = .object([edit.field.rawValue: edit.wireValue])
        extra["expected_revision"] = expectedRevision.map(JSONValue.int) ?? .null
        return try decode(ChannelSettingsWire.self, await perform("chat.channels.set", nil, extra), "chat.channels.set")
    }
}
