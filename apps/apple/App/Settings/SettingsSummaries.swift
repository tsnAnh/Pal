import Observation
import PalBotProfile
import PalConnect
import PalSettings

@MainActor
@Observable
final class SettingsSummaries {
    private(set) var apps: Loadable<ConnectDeskSummary> = .loading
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
        let service = ConnectAppsService(rpc: ConnectionRPC(model: connection), profile: nil)
        let store = ConnectCatalogStore(
            surfaces: connection.surfaces, service: service, profile: nil, account: { [connection] in connection.accountKey }
        )
        let botName = roster.displayName(forProfile: nil)
        var context = ConnectDeskContext(botName: botName)
        if let held = await store.restored() { apps = .loaded(ConnectDeskSummary(catalog: held, context: context)) }
        do {
            let fresh = try await store.refreshed()
            async let reach = service.t3Reach(in: fresh)
            async let slack = slackStatus(botName: roster.currentBotName(forProfile: nil))
            context.t3Reach = await reach
            context.bot = ConnectBotInstall(slack: await slack, botName: botName)
            apps = .loaded(ConnectDeskSummary(catalog: fresh, context: context))
        } catch is CancellationError {
            return
        } catch {
            if apps.value == nil { apps = .failed(SettingsFailure(error).message) }
        }
    }

    private func slackStatus(botName: String?) async -> MessagingStatus {
        guard let botName else { return .loading }
        let loader = ProfileMessaging.loader(
            botName: botName, source: ChatInstallSource.make(botName: botName, connection: connection), services: BotsServices(connection: connection)
        )
        return await loader.load()?.slack ?? .loading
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
