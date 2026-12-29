import Foundation
import PalAuth
import PalClient
import PalConnect
import PalDiagnostics
import PalProtocol
import PalREST
import PalRoster
import Testing

@testable import Pal

private struct NoNetwork: HTTPTransport {
    func send(_ request: URLRequest) async throws -> HTTPResult { throw URLError(.cannotConnectToHost) }
}

private let bot = "setup-route-tests"

private func catalogApp(_ slug: String, _ method: PalCatalogEntry.Method, status: PalCatalogEntry.Status = .notConnected) -> ConnectApp {
    let entry = PalCatalogEntry(slug: slug, name: slug.capitalized, method: method, status: status)
    return ConnectApp(
        id: "connector:\(slug)", name: entry.name, summary: "", category: "Other", source: .catalog(entry),
        state: status == .connected ? .connected : .disconnected
    )
}

@MainActor
private func makeModel(_ apps: [ConnectApp]) throws -> ConnectAppsModel {
    let root = FileManager.default.temporaryDirectory.appending(path: "\(bot)-\(UUID().uuidString)", directoryHint: .isDirectory)
    let identity = DeviceIdentity(deviceID: "0B7F3F2E-5A4B-4E5E-9D1C-1F2E3D4C5B6A", formFactor: .phone, appVersion: "0.1.0 (1)")
    let transport = NoNetwork()
    let connection = ConnectionModel(
        auth: try AuthSession(store: InMemoryCredentialStore(), transport: transport),
        transport: transport,
        diagnostics: .silent,
        initialBaseURL: "http://setup-route-tests.invalid",
        presence: ReachPresence(identity: identity),
        cache: CacheStore(root: root)
    )
    connection.surfaces.remember(ConnectCatalog(apps: apps), SurfaceKey.screen("connect-catalog", bot: bot))
    let pool = DeviceHostPool(connection: connection, consent: DevicePermissionPresenter(botName: { $0 }))
    return ConnectAppsModel(connection: connection, pool: pool, profile: bot, botName: "Juno", browser: UnavailableAuthorizationBrowser())
}

@MainActor
private func settle(until done: () -> Bool) async {
    for _ in 0..<200 where !done() { await Task.yield() }
}

@Suite("Connect from the permission card", .serialized)
@MainActor
struct ConnectorSetupRouteTests {
    @Test func theCardOpensTheAskingBotsAppsOnThatAppWithItsSetupPending() throws {
        let router = AppRouter()
        router.openAppSetup(profile: "helper", service: "canva")
        #if os(macOS)
        #expect(router.settingsDestination == .apps)
        #else
        #expect(router.sheet == .connectApps)
        #endif
        #expect(router.appsRequest.profile == "helper")
        #expect(router.appsRequest.focus == "connector:canva")
        #expect(router.appsRequest.setup?.isPending == true)
        let first = router.appsRequest
        router.openAppSetup(profile: "helper", service: "canva")
        #expect(router.appsRequest != first)
        router.openApps(profile: "helper", focus: "connector:canva")
        #expect(router.appsRequest.setup == nil)
    }

    @Test func aBrowserSignInAppStartsItsSignInOnceInsteadOfStoppingOnItsPage() async throws {
        let model = try makeModel([catalogApp("notion", .mcpOAuth)])
        let setup = AppsSetupRequest()
        model.land(on: "connector:notion", setup: setup)
        await settle { model.mcpSignIn != nil }
        #expect(model.sheetSignIn?.app.id == "connector:notion")
        #expect(model.details == nil)
        #expect(!setup.isPending)
        model.mcpSignIn = nil
        model.land(on: "connector:notion", setup: setup)
        await settle { model.mcpSignIn != nil }
        #expect(model.mcpSignIn == nil)
    }

    @Test func aBotTokenAppOpensItsStepFlow() async throws {
        let model = try makeModel([catalogApp("discord", .botTokenStdio)])
        model.land(on: "connector:discord", setup: AppsSetupRequest())
        await settle { model.discordFlow != nil }
        #expect(model.discordFlow?.app.id == "connector:discord")
    }

    @Test func anAppWithAGuidedClientSetupOpensThatGuide() throws {
        let model = try makeModel([catalogApp("canva", .oauthClient)])
        model.land(on: "connector:canva", setup: AppsSetupRequest())
        #expect(model.ownerSetup != nil)
    }

    @Test func anAppThatIsAlreadyConnectedIsNeverOfferedForDisconnect() async throws {
        let model = try makeModel([catalogApp("notion", .mcpOAuth, status: .connected)])
        model.land(on: "connector:notion", setup: AppsSetupRequest())
        await settle { model.mcpSignIn != nil || model.disconnectTarget != nil }
        #expect(model.disconnectTarget == nil)
        #expect(model.mcpSignIn == nil)
        #expect(model.details?.appID == "connector:notion")
    }
}
