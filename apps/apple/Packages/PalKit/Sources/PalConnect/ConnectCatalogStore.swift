import Foundation
import PalProtocol

public struct ConnectCatalogSnapshot: Codable, Sendable, Equatable {
    public let connectors: [JSONValue]?
    public let presets: [JSONValue]?
    public let skills: JSONValue?
    public let servers: [JSONValue]?

    private static let connectorKeys: Set<String> = [
        "slug", "name", "category", "icon", "method", "verified", "status", "notes", "featured", "accounts", "description",
        "source", "sign_in", "multi_account", "mcp_url", "setup_guide", "setup_progress", "allowed",
    ]
    private static let presetKeys: Set<String> = [
        "name", "description", "connector_slug", "installed", "enabled", "requires", "needs_auth_reason", "setup",
    ]
    private static let serverKeys: Set<String> = ["name", "url", "transport", "enabled", "client_id"]
    private static let skillDetailKeys: Set<String> = ["name", "description", "origin"]

    public init(connectors: [JSONValue]?, presets: [JSONValue]?, skills: JSONValue?, servers: [JSONValue]?) {
        self.connectors = connectors.map { Self.rows($0, keeping: Self.connectorKeys) }
        self.presets = presets.map { Self.rows($0, keeping: Self.presetKeys) }
        self.skills = skills.map(Self.skillsPayload)
        self.servers = servers.map { $0.compactMap(Self.server) }
    }

    private static func rows(_ rows: [JSONValue], keeping keys: Set<String>) -> [JSONValue] {
        rows.compactMap { row in
            guard case .object(let fields) = row else { return nil }
            return .object(fields.filter { keys.contains($0.key) })
        }
    }

    private static func server(_ row: JSONValue) -> JSONValue? {
        guard case .object(let fields) = row else { return nil }
        var kept = fields.filter { serverKeys.contains($0.key) }
        if let names = fields["headers"]?.arrayValue, names.allSatisfy({ $0.stringValue != nil }) { kept["headers"] = .array(names) }
        return .object(kept)
    }

    private static func skillsPayload(_ value: JSONValue) -> JSONValue {
        var kept: [String: JSONValue] = [:]
        if let groups = value["skills"] { kept["skills"] = groups }
        if let details = value["details"]?.arrayValue { kept["details"] = .array(rows(details, keeping: skillDetailKeys)) }
        return .object(kept)
    }
}

@MainActor
public final class ConnectCatalogStore {
    private let surfaces: SurfaceCache
    private let service: ConnectAppsService
    private let catalogKey: SurfaceKey
    private let snapshotKey: SurfaceKey
    private let account: () -> String

    public init(surfaces: SurfaceCache, service: ConnectAppsService, profile: String?, account: @escaping () -> String) {
        self.surfaces = surfaces
        self.service = service
        self.account = account
        catalogKey = .screen("connect-catalog", bot: profile ?? "")
        snapshotKey = .screen("connect-catalog-snapshot", bot: profile ?? "")
    }

    public var held: ConnectCatalog? { surfaces.remembered(ConnectCatalog.self, catalogKey) }

    public func restored() async -> ConnectCatalog? {
        if let held { return held }
        guard let snapshot = await surfaces.value(ConnectCatalogSnapshot.self, snapshotKey) else { return nil }
        let built = service.catalog(from: snapshot)
        surfaces.remember(built, catalogKey)
        return built
    }

    public func refreshed() async throws -> ConnectCatalog {
        let owner = account()
        let snapshot = try await service.fetch()
        guard snapshot.connectors != nil else { throw ConnectAppsError.unavailable }
        guard owner == account() else { throw ConnectAppsError.cancelled }
        let built = service.catalog(from: snapshot)
        surfaces.persist(snapshot, snapshotKey)
        surfaces.remember(built, catalogKey)
        return built
    }
}

@MainActor
public final class ConnectCatalogWarmup {
    private let store: ConnectCatalogStore
    private var running: Task<Void, Never>?
    private var refreshWanted = false

    public init(store: ConnectCatalogStore) {
        self.store = store
    }

    public var isRunning: Bool { running != nil }

    public func warm(refresh: Bool) {
        refreshWanted = refreshWanted || refresh
        guard running == nil else { return }
        running = Task(priority: .utility) { [self] in
            _ = await store.restored()
            if refreshWanted {
                refreshWanted = false
                _ = try? await store.refreshed()
            }
            running = nil
        }
    }

    public func settled() async {
        await running?.value
    }
}
