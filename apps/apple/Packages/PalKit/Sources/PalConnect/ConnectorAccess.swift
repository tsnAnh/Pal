import Foundation
import Observation
import PalProtocol

public struct ConnectorAccessBot: Codable, Sendable, Equatable, Identifiable {
    public var bot: String
    public var name: String
    public var allApps: Bool
    public var allowedCount: Int
    public var connectedCount: Int

    public var id: String { bot }

    public var summary: String {
        if allApps { return String(localized: "All apps", table: "PermissionAccess") }
        if allowedCount == 0 { return String(localized: "No apps yet", table: "PermissionAccess") }
        return String(localized: "\(allowedCount) of \(connectedCount) apps", table: "PermissionAccess")
    }

    enum CodingKeys: String, CodingKey {
        case bot, name
        case allApps = "all_apps"
        case allowedCount = "allowed_count"
        case connectedCount = "connected_count"
    }
}

public struct ConnectorAccessBots: Codable, Sendable, Equatable {
    public var readable: Bool
    public var bots: [ConnectorAccessBot]
}

public struct ConnectorAccessGrant: Decodable, Sendable, Equatable, Identifiable {
    public var bot: String
    public var name: String
    public var allowed: Bool
    public var allApps: Bool

    public var id: String { bot }

    enum CodingKeys: String, CodingKey {
        case bot, name, allowed
        case allApps = "all_apps"
    }
}

public struct ConnectorAccessGrants: Decodable, Sendable, Equatable {
    public var readable: Bool
    public var connector: String
    public var name: String
    public var connected: Bool
    public var bots: [ConnectorAccessGrant]
}

public struct ConnectorAccessService: Sendable {
    private let rpc: any ConnectRPC

    public init(rpc: any ConnectRPC) {
        self.rpc = rpc
    }

    public func bots() async throws -> ConnectorAccessBots {
        try await call(ConnectorAccessWire.botsMethod, [:])
    }

    public func setAllApps(_ on: Bool, bot: String) async throws -> ConnectorAccessBot {
        try await call(ConnectorAccessWire.setAllMethod, ["bot": .string(bot), "all_apps": .bool(on)])
    }

    public func grants(connector: String) async throws -> ConnectorAccessGrants {
        try await call(ConnectorAccessWire.getMethod, ["connector": .string(connector)])
    }

    @discardableResult
    public func setAllowed(_ allowed: Bool, connector: String, bot: String) async throws -> ConnectorAccessGrants {
        try await call(ConnectorAccessWire.setMethod, ["connector": .string(connector), "bot": .string(bot), "allowed": .bool(allowed)])
    }

    private func call<Reply: Decodable>(_ method: String, _ params: [String: JSONValue]) async throws -> Reply {
        try await rpc.call(method, .object(params)).decoded(as: Reply.self)
    }
}

@MainActor
@Observable
public final class ConnectorAccessModel {
    public enum Phase: Sendable, Equatable {
        case loading
        case loaded
        case failed
    }

    public private(set) var phase: Phase = .loading
    public private(set) var bots: [ConnectorAccessBot] = []
    public private(set) var readable = true
    public private(set) var saveFailed = false
    public private(set) var saving: Set<String> = []

    @ObservationIgnored private let service: ConnectorAccessService
    @ObservationIgnored private let surfaces: SurfaceCache
    @ObservationIgnored private var writes = 0
    private static let surfaceKey = SurfaceKey.screen("connector-access")

    public init(service: ConnectorAccessService, surfaces: SurfaceCache) {
        self.service = service
        self.surfaces = surfaces
    }

    public func load() async {
        if phase != .loaded, let saved = await surfaces.value(ConnectorAccessBots.self, Self.surfaceKey), phase != .loaded {
            adopt(saved)
        }
        if phase == .failed { phase = .loading }
        let seen = writes
        do {
            let fresh = try await service.bots()
            guard seen == writes, saving.isEmpty else { return }
            adopt(fresh)
            surfaces.persist(fresh, Self.surfaceKey)
        } catch {
            if phase != .loaded { phase = .failed }
        }
    }

    public func setAllApps(_ on: Bool, bot: String) async {
        guard !saving.contains(bot), let previous = bots.first(where: { $0.bot == bot }), previous.allApps != on else { return }
        saving.insert(bot)
        defer { saving.remove(bot) }
        writes += 1
        saveFailed = false
        var optimistic = previous
        optimistic.allApps = on
        replace(optimistic)
        do {
            replace(try await service.setAllApps(on, bot: bot))
            surfaces.persist(ConnectorAccessBots(readable: readable, bots: bots), Self.surfaceKey)
        } catch {
            replace(previous)
            saveFailed = true
        }
    }

    public func clearSaveFailure() {
        saveFailed = false
    }

    private func adopt(_ found: ConnectorAccessBots) {
        bots = found.bots
        readable = found.readable
        phase = .loaded
    }

    private func replace(_ row: ConnectorAccessBot) {
        guard let index = bots.firstIndex(where: { $0.bot == row.bot }) else { return }
        bots[index] = row
    }
}

@MainActor
@Observable
public final class ConnectorGrantsModel {
    public static let collapsedLimit = 4

    public private(set) var grants: ConnectorAccessGrants?
    public private(set) var saving: Set<String> = []
    public private(set) var saveFailed = false
    public private(set) var loadFailed = false
    public var showsAll = false

    @ObservationIgnored private let service: ConnectorAccessService
    @ObservationIgnored private let connector: String
    @ObservationIgnored private var writes = 0

    public init(service: ConnectorAccessService, connector: String) {
        self.service = service
        self.connector = connector
    }

    public var shownBots: [ConnectorAccessGrant] {
        let bots = grants?.bots ?? []
        return showsAll ? bots : Array(bots.prefix(Self.collapsedLimit))
    }

    public var hidesBots: Bool { shownBots.count < (grants?.bots.count ?? 0) }

    public func load() async {
        let seen = writes
        loadFailed = false
        do {
            let found = try await service.grants(connector: connector)
            guard seen == writes, saving.isEmpty else { return }
            grants = found
        } catch {
            loadFailed = true
        }
    }

    public func setAllowed(_ allowed: Bool, bot: String) async -> Bool {
        guard !saving.contains(bot), let previous = row(bot), previous.allowed != allowed else { return false }
        saving.insert(bot)
        defer { saving.remove(bot) }
        writes += 1
        saveFailed = false
        var optimistic = previous
        optimistic.allowed = allowed
        replace(optimistic)
        do {
            let fresh = try await service.setAllowed(allowed, connector: connector, bot: bot)
            if saving.count == 1 {
                grants = fresh
            } else if let settled = fresh.bots.first(where: { $0.bot == bot }) {
                replace(settled)
            }
            return true
        } catch {
            replace(previous)
            saveFailed = true
            return false
        }
    }

    private func row(_ bot: String) -> ConnectorAccessGrant? {
        grants?.bots.first { $0.bot == bot }
    }

    private func replace(_ row: ConnectorAccessGrant) {
        guard let index = grants?.bots.firstIndex(where: { $0.bot == row.bot }) else { return }
        grants?.bots[index] = row
    }
}
