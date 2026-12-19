import Foundation

public enum ServiceKind: String, Sendable, CaseIterable {
    case slack
    case upwork
    case google = "google-workspace"

    public var connectorSlug: String { rawValue }
}

public protocol ServiceSuggestion: Sendable {
    var requiredService: ServiceKind? { get }
}

public struct ConnectedServices: Sendable, Equatable {
    public static let unknown = ConnectedServices(catalog: nil)

    private let connected: Set<String>?

    public init(catalog: ConnectCatalog?) {
        connected = catalog.map { catalog in
            Set(catalog.apps.compactMap { app -> String? in
                guard app.isConnected else { return nil }
                switch app.source {
                case .catalog(let entry): return entry.slug
                case .mcp(let name, _): return name
                case .custom: return nil
                case .googleWorkspace: return ServiceKind.google.connectorSlug
                }
            })
        }
    }

    public init(connected services: Set<ServiceKind>) {
        connected = Set(services.map(\.connectorSlug))
    }

    public var isKnown: Bool { connected != nil }

    public func isConnected(_ service: ServiceKind) -> Bool {
        connected?.contains(service.connectorSlug) ?? false
    }

    public func visible<S: ServiceSuggestion>(_ suggestions: [S]) -> [S] {
        suggestions.filter { suggestion in
            suggestion.requiredService.map(isConnected) ?? true
        }
    }
}

public struct BotConnectedApp: Identifiable, Sendable, Equatable {
    public enum Health: Sendable, Equatable {
        case connected
        case signInExpired
    }

    public let app: ConnectApp
    public let health: Health

    public var id: String { app.id }

    public var line: String { app.accountLine ?? app.category }
}

extension ConnectCatalog {
    public var botApps: [BotConnectedApp] {
        let apps = apps.compactMap { app -> BotConnectedApp? in
            switch app.state {
            case .connected: BotConnectedApp(app: app, health: .connected)
            case .needsAuthorization: BotConnectedApp(app: app, health: .signInExpired)
            case .disconnected, .needsSetup: nil
            }
        }
        return apps.filter { $0.health == .signInExpired } + apps.filter { $0.health == .connected }
    }
}
