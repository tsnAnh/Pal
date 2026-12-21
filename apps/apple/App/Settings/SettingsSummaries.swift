import Observation
import PalBotProfile
import PalConnect
import PalSettings

struct AppsTileSummary {
    let connected: Int
    let attention: Int
    let logos: [ConnectApp]

    init(_ catalog: ConnectCatalog) {
        let apps = catalog.connectedApps
        connected = apps.count
        attention = apps.filter { $0.state == .needsAuthorization }.count
        logos = Array(apps.prefix(3))
    }
}

@MainActor
@Observable
final class SettingsSummaries {
    private(set) var apps: Loadable<AppsTileSummary> = .loading
    private(set) var hostUpdate: HostUpdateCheck?
    let models: BotModelsOverviewModel
    let computer: BotComputerSettingsModel
    let vault: VaultModel
    let botNotifications: BotNotificationsModel

    @ObservationIgnored private let connection: ConnectionModel
    @ObservationIgnored private let roster: RosterModel

    init(connection: ConnectionModel, roster: RosterModel) {
        self.connection = connection
        self.roster = roster
        let gateway = BotsGateway { [connection] method, params in try await connection.rpc(method, params) }
        models = BotModelsOverviewModel(client: BotModelsOverviewClient(gateway: gateway), surfaces: connection.surfaces)
        computer = BotComputerSettingsModel(surfaces: connection.surfaces)
        vault = VaultModel(surfaces: connection.surfaces)
        botNotifications = BotNotificationsModel(surfaces: connection.surfaces)
    }

    func load(api: SettingsAPI) async {
        hostUpdate = HostUpdateModel.cachedCheck(in: connection.surfaces)
        async let appsLoad: Void = loadApps()
        async let modelsLoad: Void = models.load()
        async let computerLoad: Void = computer.load(api: api)
        async let vaultLoad: Void = vault.load(api: api)
        async let notificationsLoad: Void = botNotifications.load(bots: roster.bots, api: api)
        _ = await (appsLoad, modelsLoad, computerLoad, vaultLoad, notificationsLoad)
    }

    private func loadApps() async {
        let connection = connection
        let store = ConnectCatalogStore(
            surfaces: connection.surfaces, service: ConnectAppsService(rpc: ConnectionRPC(model: connection), profile: nil), profile: nil,
            account: { [connection] in connection.accountKey }
        )
        if let held = await store.restored() { apps = .loaded(AppsTileSummary(held)) }
        do {
            apps = .loaded(AppsTileSummary(try await store.refreshed()))
        } catch is CancellationError {
            return
        } catch {
            if apps.value == nil { apps = .failed(SettingsFailure(error).message) }
        }
    }

    var primaryModelText: String? {
        let rows = models.rows
        let primary = roster.primaryBot.flatMap { bot in rows.first { $0.name == bot.name } } ?? rows.first
        return primary?.chat.modelText
    }

    var notificationsSummary: NotificationsTileSummary {
        NotificationsTileSummary(botNames: roster.bots.map(\.name), flags: botNotifications.flags)
    }
}
