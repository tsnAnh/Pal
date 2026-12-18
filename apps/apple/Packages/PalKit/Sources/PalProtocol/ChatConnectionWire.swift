import Foundation

public struct ChatConnectionWire: Decodable, Sendable, Hashable {
    public var providerId: String
    public var connected: Bool
    public var needsReauth: Bool
    public var workspaceId: String?
    public var workspaceName: String?
    public var sendGrant: Bool

    public init(
        providerId: String, connected: Bool, needsReauth: Bool = false, workspaceId: String? = nil, workspaceName: String? = nil,
        sendGrant: Bool = false
    ) {
        self.providerId = providerId
        self.connected = connected
        self.needsReauth = needsReauth
        self.workspaceId = workspaceId
        self.workspaceName = workspaceName
        self.sendGrant = sendGrant
    }

    enum CodingKeys: String, CodingKey {
        case connected
        case providerId = "provider_id", needsReauth = "needs_reauth", workspaceId = "workspace_id", workspaceName = "workspace_name"
        case sendGrant = "send_grant"
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        providerId = try container.decode(String.self, forKey: .providerId)
        connected = try container.decode(Bool.self, forKey: .connected)
        needsReauth = try container.decodeIfPresent(Bool.self, forKey: .needsReauth) ?? false
        workspaceId = try container.decodeIfPresent(String.self, forKey: .workspaceId)
        workspaceName = try container.decodeIfPresent(String.self, forKey: .workspaceName)
        sendGrant = try container.decodeIfPresent(Bool.self, forKey: .sendGrant) ?? false
    }
}

public struct ChatConnectionListResult: Decodable, Sendable, Hashable {
    public var connections: [ChatConnectionWire]
}

public struct ChatSendGrantResult: Decodable, Sendable, Hashable {
    public var providerId: String
    public var enabled: Bool

    enum CodingKeys: String, CodingKey {
        case providerId = "provider_id", enabled
    }
}
