import Foundation
import PalConnect
import PalProtocol
import Testing

private actor Gate {
    private var isOpen = false
    private var waiters: [CheckedContinuation<Void, Never>] = []

    func pass() async {
        if isOpen { return }
        await withCheckedContinuation { waiters.append($0) }
    }

    func arrivals() -> Int { waiters.count }

    func open() {
        isOpen = true
        for waiter in waiters { waiter.resume() }
        waiters = []
    }
}

private struct GatedRPC: ConnectRPC {
    let gate: Gate
    let inner: CustomRPC

    func call(_ method: String, _ params: JSONValue) async throws -> JSONValue {
        await gate.pass()
        return try await inner.call(method, params)
    }
}

private let slack: JSONValue = [
    "slug": "slack", "name": "Slack", "description": "", "category": "Communication", "icon": "plugin_glyph",
    "method": "mcp_oauth", "verified": true, "mcp_url": "https://mcp.example/mcp", "status": "connected",
]

private func healthy() -> CustomRPC {
    CustomRPC([
        "connectors.catalog": { _ in ["connectors": [slack]] },
        "mcp.catalog": { _ in ["servers": []] },
        "mcp.servers.list": { _ in ["servers": []] },
        "skills.manage": { _ in ["skills": [:]] },
    ])
}

@Suite("Connect catalog warm-up")
@MainActor
struct ConnectCatalogWarmupTests {
    private let disk = CacheStore(
        root: FileManager.default.temporaryDirectory.appending(path: "connect-warmup-\(UUID().uuidString)", directoryHint: .isDirectory)
    )

    private func session() -> SurfaceCache { SurfaceCache(store: disk, account: { "a|me" }) }

    private func store(_ surfaces: SurfaceCache, _ rpc: any ConnectRPC) -> ConnectCatalogStore {
        ConnectCatalogStore(surfaces: surfaces, service: ConnectAppsService(rpc: rpc, profile: nil), profile: nil, account: { "a|me" })
    }

    @Test func warmingFillsTheCacheBeforeTheFirstOpen() async {
        let surfaces = session()
        let opened = store(surfaces, CustomRPC([:]))
        #expect(opened.held == nil)

        let warmup = ConnectCatalogWarmup(store: store(surfaces, healthy()))
        warmup.warm(refresh: true)
        await warmup.settled()

        #expect(opened.held?.apps.map(\.name) == ["Slack"])
        #expect(warmup.isRunning == false)
    }

    @Test func warmingNeverBlocksTheCallerAndRunsOnlyOnceAtATime() async {
        let gate = Gate()
        let rpc = healthy()
        let surfaces = session()
        let warmup = ConnectCatalogWarmup(store: store(surfaces, GatedRPC(gate: gate, inner: rpc)))

        warmup.warm(refresh: true)
        warmup.warm(refresh: true)
        warmup.warm(refresh: false)
        #expect(warmup.isRunning)
        #expect(store(surfaces, CustomRPC([:])).held == nil)

        await gate.open()
        await warmup.settled()

        #expect(rpc.methods().filter { $0 == "connectors.catalog" }.count == 1)
        #expect(store(surfaces, CustomRPC([:])).held?.apps.map(\.name) == ["Slack"])
    }

    @Test func aWarmUpAtLaunchRestoresFromDiskWithoutAnyRequest() async throws {
        _ = try await store(session(), healthy()).refreshed()

        let silent = CustomRPC([:])
        let next = session()
        let warmup = ConnectCatalogWarmup(store: store(next, silent))
        warmup.warm(refresh: false)
        await warmup.settled()

        #expect(store(next, silent).held?.apps.map(\.name) == ["Slack"])
        #expect(silent.methods().isEmpty)
    }

    @Test func aFailedWarmUpIsSilentAndKeepsWhatWasCached() async throws {
        let surfaces = session()
        let empty = ConnectCatalogWarmup(store: store(surfaces, CustomRPC([:])))
        empty.warm(refresh: true)
        await empty.settled()
        #expect(store(surfaces, CustomRPC([:])).held == nil)

        _ = try await store(surfaces, healthy()).refreshed()
        let failing = ConnectCatalogWarmup(store: store(surfaces, CustomRPC([:])))
        failing.warm(refresh: true)
        await failing.settled()
        #expect(store(surfaces, CustomRPC([:])).held?.apps.map(\.name) == ["Slack"])
    }

    @Test func aWarmUpThatFinishesAfterTheAccountChangedStoresNothing() async {
        let gate = Gate()
        let surfaces = session()
        let owner = OwnerBox("a|me")
        let service = ConnectAppsService(rpc: GatedRPC(gate: gate, inner: healthy()), profile: nil)
        let warmup = ConnectCatalogWarmup(
            store: ConnectCatalogStore(surfaces: surfaces, service: service, profile: nil, account: { owner.value })
        )
        warmup.warm(refresh: true)
        var polls = 0
        while await gate.arrivals() == 0, polls < 1000 {
            try? await Task.sleep(for: .milliseconds(5))
            polls += 1
        }
        owner.value = "b|other"
        await gate.open()
        await warmup.settled()

        #expect(await session().value(ConnectCatalogSnapshot.self, .screen("connect-catalog-snapshot", bot: "")) == nil)
        #expect(store(surfaces, CustomRPC([:])).held == nil)
    }
}

private final class OwnerBox: @unchecked Sendable {
    var value: String
    init(_ value: String) { self.value = value }
}
