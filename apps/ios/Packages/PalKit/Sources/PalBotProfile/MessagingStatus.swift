import Foundation
import PalProtocol

public enum MessagingProvider: String, Sendable, CaseIterable {
    case slack
    case discord
}

public enum MessagingStatus: Equatable, Sendable {
    case loading
    case notAdded
    case live(name: String?)
    case needsReinstall(name: String?)
    case unavailable

    public init(_ wire: ChatConnectionWire) {
        let name = wire.workspaceName.flatMap { $0.isEmpty ? nil : $0 }
        if wire.needsReauth {
            self = .needsReinstall(name: name)
        } else {
            self = wire.connected ? .live(name: name) : .notAdded
        }
    }

    public var isKnown: Bool {
        switch self {
        case .notAdded, .live, .needsReinstall: true
        case .loading, .unavailable: false
        }
    }
}

public enum MessagingTap: Equatable, Sendable {
    case open
    case retry
}

public struct MessagingStatuses: Equatable, Sendable {
    public private(set) var slack = MessagingStatus.loading
    public private(set) var discord = MessagingStatus.loading

    public init() {}

    public subscript(provider: MessagingProvider) -> MessagingStatus {
        switch provider {
        case .slack: slack
        case .discord: discord
        }
    }

    public func tap(_ provider: MessagingProvider) -> MessagingTap {
        self[provider] == .unavailable ? .retry : .open
    }

    public mutating func beginRetry() {
        if slack == .unavailable { slack = .loading }
        if discord == .unavailable { discord = .loading }
    }

    public mutating func apply(_ loaded: MessagingStatusLoader.Loaded) {
        slack = Self.merged(slack, loaded.slack)
        discord = Self.merged(discord, loaded.discord)
    }

    private static func merged(_ current: MessagingStatus, _ incoming: MessagingStatus) -> MessagingStatus {
        incoming == .unavailable && current.isKnown ? current : incoming
    }
}

public struct MessagingStatusLoader: Sendable {
    public struct Loaded: Equatable, Sendable {
        public var slack: MessagingStatus
        public var discord: MessagingStatus

        public init(slack: MessagingStatus, discord: MessagingStatus) {
            self.slack = slack
            self.discord = discord
        }
    }

    private let client: any ChatConnectionClient
    private let legacySlack: @Sendable () async -> MessagingStatus?

    public init(client: any ChatConnectionClient, legacySlack: @escaping @Sendable () async -> MessagingStatus?) {
        self.client = client
        self.legacySlack = legacySlack
    }

    public func load() async -> Loaded? {
        do {
            let connections = try await client.connections()
            return Loaded(slack: Self.status(.slack, in: connections), discord: Self.status(.discord, in: connections))
        } catch is CancellationError {
            return nil
        } catch ChatInstallClientError.unsupported {
            guard let slack = await legacySlack() else { return nil }
            return Loaded(slack: slack, discord: .unavailable)
        } catch {
            return Loaded(slack: .unavailable, discord: .unavailable)
        }
    }

    private static func status(_ provider: MessagingProvider, in connections: [ChatConnectionWire]) -> MessagingStatus {
        connections.first { $0.providerId == provider.rawValue }.map(MessagingStatus.init) ?? .unavailable
    }
}

public extension ChatConnectionWire {
    var scope: ChatInstallScope { ChatInstallScope(provider: providerId, workspace: workspaceId ?? "") }
}
