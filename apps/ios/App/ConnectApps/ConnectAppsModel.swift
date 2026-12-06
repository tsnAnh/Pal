import Foundation
import PalAuth
import PalBotProfile
import PalClient
import PalConnect
import PalDesign
import PalDevice
import PalDiagnostics
import PalProtocol
import Observation
import os

struct ConnectionRPC: ConnectRPC {
    let model: ConnectionModel
    var tally: OSAllocatedUnfairLock<Int>?

    func call(_ method: String, _ params: JSONValue) async throws -> JSONValue {
        tally?.withLock { $0 += 1 }
        return try await model.rpc(method, params)
    }
}

struct ConnectNotice: Identifiable {
    let id = UUID()
    let title: String
    let message: String
}

struct CredentialPrompt: Identifiable {
    let id = UUID()
    let app: ConnectApp
    let keys: [String]
    var account: ConnectorAccountTarget?
}

struct ConnectorDetailsRoute: Hashable {
    let appID: String
}

struct CapabilityKeyRequest: Identifiable, Equatable {
    let capability: String
    let keyName: String
    var id: String { keyName }
}

enum ConnectDisconnectTarget: Identifiable {
    case app(ConnectApp)

    var id: String {
        switch self {
        case .app(let app): app.id
        }
    }

    var name: String {
        switch self {
        case .app(let app): app.name
        }
    }
}

@MainActor
@Observable
final class ConnectAppsModel {
    enum Phase: Equatable {
        case loading
        case ready
        case unavailable
    }

    enum Mode {
        case list
        case customConnector(CustomConnectorModel)
    }

    enum CapabilitiesPhase: Equatable {
        case hidden
        case loading
        case ready([CapabilityRow])
        case failed
    }

    private(set) var phase: Phase = .loading
    var capabilitiesPhase: CapabilitiesPhase = .hidden
    private(set) var catalog = ConnectCatalog()
    var busy: Set<String> = []
    var query = ""
    var notice: ConnectNotice?
    var credentialPrompt: CredentialPrompt?
    var keyRequest: CapabilityKeyRequest?
    var keyState: SecretEntryState = .idle
    var disconnectTarget: ConnectDisconnectTarget?
    var showsSkills = false
    var mcpSignIn: McpSignInController?
    var ownerSetup: OwnerSetupModel?
    var showsSlack = false
    var slackStatus = ProfileSlackStatus.loading
    var t3Flow: AddressFlowItem?
    var shopifyFlow: AddressFlowItem?
    var t3Reach: T3Reach?
    var discordFlow: DiscordFlowSession?
    var googleAdsFlow: GoogleAdsFlowSession?
    let slackTarget: SlackTarget?
    var failures: [String: String] = [:]
    var setupRecords: [SetupProgressRecord] = []
    private(set) var mode: Mode = .list
    var chip = ConnectChip.all
    var navigation = ConnectMacNavigation()
    var expandedSections: Set<String> = []
    var showsAllInstalled = false
    var rootDetails: ConnectorDetailsRoute?
    var installedDetails: ConnectorDetailsRoute?
    private(set) var justConnected: Set<String> = []
    @ObservationIgnored private(set) var catalogRevision = 0
    @ObservationIgnored var detailsModels: [String: ConnectorDetailsModel] = [:]
    @ObservationIgnored var rowCache: ConnectRowCache?
    @ObservationIgnored var macCache: ConnectMacCache?
    @ObservationIgnored var rowBuilds = 0
    @ObservationIgnored var sectionBuilds = 0
    @ObservationIgnored private var openInterval: PerfInterval?
    private let rpcTally: OSAllocatedUnfairLock<Int>

    let botName: String
    let devices: DeviceConnectorsModel
    let profile: String?
    let service: ConnectAppsService
    let capabilitiesService: CapabilitiesService
    private let skillsService: SkillsCatalogService
    private let bots: [CustomConnectorBot]
    private let currentBot: String?
    let diagnostics = Diagnostics.osLog()
    let surfaces: SurfaceCache
    private let store: ConnectCatalogStore
    var capabilitiesKey: SurfaceKey { .screen("connect-capabilities", bot: capabilityProfile ?? "") }

    init(
        connection: ConnectionModel, pool: DeviceHostPool, profile: String?, botName: String, browser: any AuthorizationBrowser,
        bots: [CustomConnectorBot] = [], currentBot: String? = nil
    ) {
        let tally = OSAllocatedUnfairLock(initialState: 0)
        rpcTally = tally
        self.profile = profile
        self.botName = botName
        devices = DeviceConnectorsModel(pool: pool, profile: profile, surfaces: connection.surfaces)
        self.bots = bots
        self.currentBot = currentBot
        slackTarget = (profile ?? currentBot).map { name in
            SlackTarget(
                botName: name, displayName: botName, spec: bots.first(where: { $0.name == name })?.spec,
                services: BotsServices(connection: connection), source: ChatInstallSource.make(botName: name, connection: connection)
            )
        }
        let signInRPC = OAuthClientScript.wrap(McpSignInScript.wrap(ConnectionRPC(model: connection, tally: tally)))
        let connectService = ConnectAppsService(
            rpc: ConnectorDetailsScript.wrap(ShopifyScript.wrap(signInRPC)), profile: profile,
            browser: McpSignInScript.browser(OAuthClientScript.browser(browser)),
            systemBrowser: SystemBrowserAuthorization(), nativeSignIn: NativeMcpSignIn.native(connection: connection), diagnostics: .osLog()
        )
        service = connectService
        skillsService = SkillsCatalogService(rpc: ConnectionRPC(model: connection, tally: tally), profile: profile, diagnostics: .osLog())
        capabilitiesService = CapabilitiesService(gateway: BotsGateway(call: CapabilitiesScript.wrap { method, params in
            tally.withLock { $0 += 1 }
            return try await connection.rpc(method, params)
        }))
        surfaces = connection.surfaces
        store = ConnectCatalogStore(
            surfaces: connection.surfaces, service: connectService, profile: profile,
            account: { [weak connection] in connection?.accountKey ?? "" }
        )
        if let held = store.held {
            catalog = held
            phase = .ready
        }
        if capabilityProfile != nil, let rows = surfaces.remembered([CapabilityRow].self, capabilitiesKey) {
            capabilitiesPhase = .ready(rows)
        }
    }

    var customConnector: CustomConnectorModel? {
        if case .customConnector(let connector) = mode { connector } else { nil }
    }

    var capabilityProfile: String? { profile ?? currentBot }

    var trimmedQuery: String { query.trimmingCharacters(in: .whitespacesAndNewlines) }

    var searchedApps: [ConnectApp] { catalog.matching(trimmedQuery) }

    var searchedSkills: [InstalledSkill] { catalog.matchingSkills(trimmedQuery) }

    func start() async {
        openInterval = PalPerf.begin("connect.open")
        rpcTally.withLock { $0 = 0 }
        Task { await loadSlack() }
        if catalog.apps.isEmpty, let restored = await store.restored() { adopt(restored) }
        await reload()
        Task { await devices.start() }
        await loadCapabilities()
        PalPerf.event("connect.start.burst", count: rpcTally.withLock { $0 })
    }

    func noteListRendered() {
        openInterval?.end()
        openInterval = nil
    }

    func makeSkillsModel() -> SkillsCatalogModel { SkillsCatalogModel(service: skillsService, profile: profile, surfaces: surfaces) }

    func stop() async {
        await customConnector?.discard()
    }

    private func adopt(_ fresh: ConnectCatalog) {
        if fresh != catalog {
            catalog = fresh
            catalogRevision += 1
        }
        phase = .ready
    }

    func reload() async {
        do {
            adopt(try await store.refreshed())
            setupRecords = (try? await service.setupProgress()) ?? []
            Task { await probeT3Code() }
        } catch {
            if catalog.apps.isEmpty { phase = .unavailable }
        }
    }

    func connect(_ app: ConnectApp, credentials: [String: String] = [:], account: ConnectorAccountTarget? = nil) async {
        if account == nil, presentsDiscordFlow(app) || presentsSetupGuide(app) { return }
        if account == nil, app.isGoogleAds {
            await openGoogleAds(app)
            return
        }
        if app.usesMcpSignIn {
            beginMcpSignIn(app, account: account)
            return
        }
        busy.insert(app.id)
        failures[app.id] = nil
        defer { busy.remove(app.id) }
        do {
            try await service.connect(app, credentials: credentials, account: account)
            if let failure = await service.tokenFailure(app, account: account?.name) {
                report(failure == .authRefused ? "\(app.name) didn't accept that token. Check it and try again." : failure.message)
            }
        } catch let error as ConnectAppsError {
            handle(error, app: app, account: account)
        } catch {
            fail(app, "Couldn't connect \(app.name). Try again.")
        }
        await reload()
        if catalog.apps.contains(where: { $0.id == app.id && $0.state == .connected }) { justConnected.insert(app.id) }
    }

    func beginMcpSignIn(_ app: ConnectApp, account: ConnectorAccountTarget? = nil) {
        guard mcpSignIn == nil else { return }
        failures[app.id] = nil
        mcpSignIn = McpSignInController(
            app: app, service: service, platform: ConnectorPlatform.current, account: account,
            openLink: { ExternalLink.open($0) },
            finished: { [weak self] in await self?.reload() }
        )
    }

    func manageAccounts(_ app: ConnectApp) {
        disconnectTarget = .app(app)
    }

    func addCustomConnector() {
        mode = .customConnector(makeCustomConnector(existing: nil))
    }

    func manage(_ app: ConnectApp) {
        guard case .custom(let info) = app.source else { return }
        mode = .customConnector(makeCustomConnector(existing: info))
    }

    func leaveCustomConnector() async {
        await customConnector?.discard()
        mode = .list
        await reload()
    }

    private func makeCustomConnector(existing: CustomConnectorInfo?) -> CustomConnectorModel {
        CustomConnectorModel(
            service: service, existing: existing, bots: bots, currentBot: currentBot,
            reload: { [weak self] in await self?.reload() },
            leave: { [weak self] in self?.mode = .list }
        )
    }

    func disconnect(_ target: ConnectDisconnectTarget) async {
        switch target {
        case .app(let app):
            busy.insert(app.id)
            defer { busy.remove(app.id) }
            do { try await service.disconnect(app) } catch { report("Couldn't disconnect \(app.name). Try again.") }
            await reload()
        }
    }

    func handle(_ error: ConnectAppsError, app: ConnectApp, account: ConnectorAccountTarget? = nil) {
        switch error {
        case .cancelled:
            if app.requiresAppSignIn { failures[app.id] = McpOAuthError.cancelled.reason }
        case .signInFailed(let reason): failures[app.id] = reason
        case .signInRefused(let failure, _): failures[app.id] = failure.reason
        case .credentialsRequired(let keys): credentialPrompt = CredentialPrompt(app: app, keys: keys, account: account)
        case .unavailable, .failed, .faulted, .oauthClient, .adminApprovalPending, .accountName: fail(app, "Couldn't connect \(app.name). Try again.")
        }
    }

    func fail(_ app: ConnectApp, _ message: String) {
        if app.requiresAppSignIn {
            failures[app.id] = message
        } else {
            report(message)
        }
    }

    func report(_ message: String) {
        notice = ConnectNotice(title: "Connect apps", message: message)
    }
}
