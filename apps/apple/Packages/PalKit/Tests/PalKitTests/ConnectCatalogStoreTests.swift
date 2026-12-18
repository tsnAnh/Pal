import Foundation
import PalConnect
import PalProtocol
import Testing

private let notion: JSONValue = [
    "name": "notion", "url": "https://mcp.notion.example/mcp", "enabled": true,
    "headers": ["X-Team": "s3cret-header-value"], "env": ["API_KEY": "s3cret-env"],
]
private let review: JSONValue = ["name": "review", "description": "d", "origin": "local", "token": "s3cret-skill"]

private func names(_ catalog: ConnectCatalog?) -> [String] {
    (catalog?.apps ?? []).filter { $0.id.hasPrefix("connector:") }.map(\.name)
}

@Suite("Connect catalog cache")
@MainActor
struct ConnectCatalogStoreTests {
    private let disk = CacheStore(
        root: FileManager.default.temporaryDirectory.appending(path: "connect-catalog-\(UUID().uuidString)", directoryHint: .isDirectory)
    )

    private func session() -> SurfaceCache { SurfaceCache(store: disk, account: { "a|me" }) }

    private func store(_ surfaces: SurfaceCache, _ rpc: CustomRPC) -> ConnectCatalogStore {
        ConnectCatalogStore(surfaces: surfaces, service: ConnectAppsService(rpc: rpc, profile: nil), profile: nil, account: { "a|me" })
    }

    private func gateway(_ slugs: [String], extra: JSONValue = [:]) -> CustomRPC {
        let rows = slugs.map { slug -> JSONValue in
            var row: [String: JSONValue] = [
                "slug": .string(slug), "name": .string(slug.capitalized), "description": "", "category": "Communication",
                "icon": "plugin_glyph", "method": "mcp_oauth", "verified": true, "mcp_url": "https://mcp.example/mcp",
                "status": "connected",
            ]
            for (key, value) in extra.objectValue ?? [:] { row[key] = value }
            return .object(row)
        }
        return CustomRPC([
            "connectors.catalog": { _ in ["connectors": .array(rows)] },
            "mcp.catalog": { _ in ["servers": []] },
            "mcp.servers.list": { _ in ["servers": [notion]] },
            "skills.manage": { _ in ["skills": ["dev": ["review"]], "details": [review]] },
        ])
    }

    private func failing() -> CustomRPC { CustomRPC([:]) }

    @Test func aCachedListIsHeldBeforeAnyRequestIsMade() async throws {
        let first = session()
        _ = try await store(first, gateway(["slack"])).refreshed()

        let next = session()
        let silent = failing()
        let reopened = store(next, silent)
        #expect(reopened.held == nil)
        let restored = await reopened.restored()
        #expect(names(restored) == ["Slack"])
        #expect(names(reopened.held) == ["Slack"])
        #expect(silent.methods().isEmpty)
    }

    @Test func aRefreshReplacesTheListAndTheStoredCopy() async throws {
        let first = session()
        _ = try await store(first, gateway(["slack"])).refreshed()
        let refreshed = try await store(first, gateway(["slack", "linear"])).refreshed()
        #expect(names(refreshed) == ["Linear", "Slack"])
        #expect(store(first, failing()).held == refreshed)

        let restored = await store(session(), failing()).restored()
        #expect(names(restored) == ["Linear", "Slack"])
    }

    @Test func aFailedRefreshKeepsTheCachedList() async throws {
        let surfaces = session()
        _ = try await store(surfaces, gateway(["slack"])).refreshed()

        let offline = store(surfaces, failing())
        await #expect(throws: ConnectAppsError.unavailable) { try await offline.refreshed() }
        #expect(names(offline.held) == ["Slack"])

        let appsMissing = CustomRPC(["mcp.catalog": { _ in ["servers": []] }])
        let partial = store(surfaces, appsMissing)
        await #expect(throws: ConnectAppsError.unavailable) { try await partial.refreshed() }
        #expect(names(partial.held) == ["Slack"])
        #expect(names(await store(session(), failing()).restored()) == ["Slack"])
    }

    @Test func noSecretReachesTheCache() async throws {
        let surfaces = session()
        let extra: JSONValue = ["bearer_token": "s3cret-row", "client_secret": "s3cret-client", "env": ["KEY": "s3cret-env"]]
        _ = try await store(surfaces, gateway(["slack"], extra: extra)).refreshed()
        _ = await session().value(ConnectCatalogSnapshot.self, .screen("connect-catalog-snapshot", bot: ""))
        disk.drain()

        let walker = FileManager.default.enumerator(at: disk.root, includingPropertiesForKeys: nil)
        let files = walker?.allObjects as? [URL] ?? []
        let stored = files.compactMap { try? String(contentsOf: $0, encoding: .utf8) }.joined()
        #expect(stored.contains("Slack") || stored.contains("slack"))
        #expect(stored.contains("notion"))
        #expect(stored.contains("s3cret") == false)
    }
}
