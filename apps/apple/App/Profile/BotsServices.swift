import PalBotProfile
import PalChat
import PalClient
import PalConnect
import PalDiagnostics
import PalProtocol
import PalRFB

struct BotsServices: Sendable {
    let profiles: BotProfileService
    let library: LibraryService
    let routines: RoutineService
    let routineOffers: @MainActor @Sendable (String) -> RoutineOfferFeed
    let slack: SlackService
    let reloadSlack: @Sendable (String) async throws -> Bool
    let telegram: TelegramService
    let messagingSettings: MessagingSettingsService
    let gatewayService: GatewayServiceClient
    let connectCatalog: @Sendable (String) async throws -> ConnectCatalog
    let ownerConnectService: @Sendable () -> ConnectAppsService
    let computer: ComputerService
    let teach: TeachService
    let rooms: @Sendable (String) -> RoomsService
    let openDisplayStream: @Sendable (ComputerObservation) async throws -> any RFBTransport
    let models: @Sendable (String) -> BotModelClient
    let persona: @Sendable (String) -> BotPersonaClient
    let keys: BotKeysService
    let templateImport: TemplateImportClient
    let surfaces: SurfaceCache

    @MainActor
    init(connection: ConnectionModel) {
        let gateway = BotsGateway { method, params in try await connection.rpc(method, params) }
        profiles = BotProfileService(gateway: gateway, diagnostics: .osLog())
        library = LibraryService(gateway: gateway)
        routines = RoutineService(gateway: gateway)
        routineOffers = { RoutineOfferFeed(botName: $0, connection: connection) }
        slack = SlackService(gateway: BotsGateway { method, params in
            if let scripted = await ScriptedSlackGateway.shared?.answer(method) { return scripted }
            return try await connection.rpc(method, params)
        })
        reloadSlack = { profile in
            if let scripted = await ScriptedSlackGateway.shared?.reload() { return scripted }
            guard let client = await connection.client else { throw PalClientError.notSignedIn }
            return try await client.reloadMessagingPlatform("slack", profile: profile)
        }
        telegram = TelegramService(gateway: gateway)
        messagingSettings = MessagingSettingsService(gateway: gateway)
        gatewayService = GatewayServiceClient(gateway: gateway)
        connectCatalog = { profile in
            try await ConnectAppsService(rpc: ConnectorDetailsScript.wrap(ConnectionRPC(model: connection)), profile: profile).load()
        }
        ownerConnectService = { ConnectAppsService(rpc: ConnectionRPC(model: connection), profile: nil) }
        computer = ComputerService(gateway: gateway)
        models = { profile in BotModelClient(gateway: gateway, profile: profile) }
        keys = BotKeysService(gateway: gateway)
        templateImport = TemplateImportClient(gateway: gateway)
        surfaces = connection.surfaces
        persona = { profile in BotPersonaClient(gateway: gateway, profile: profile) }
        teach = TeachService(gateway: gateway)
        rooms = { RoomsService(gateway: gateway, profile: $0) }
        openDisplayStream = { observation in
            try await connection.displayTransport(path: observation.path, ticket: observation.ticket)
        }
    }
}

@MainActor
final class BotsKit {
    let services: BotsServices
    let sharer: TemplateSharer
    private let connection: ConnectionModel
    private var teachModels: [String: TeachModel] = [:]

    init(connection: ConnectionModel) {
        let services = BotsServices(connection: connection)
        self.services = services
        self.connection = connection
        sharer = TemplateSharer(services: services)
    }

    func teach(for name: String, displayName: String) -> TeachModel {
        if let existing = teachModels[name] { return existing }
        let turn = BotChatHiddenTurn(connector: LiveChatConnector(connection: connection))
        let model = TeachModel(
            botName: name,
            displayName: displayName,
            service: services.teach,
            deliver: { botName, prompt in try await turn.deliver(prompt, to: botName) }
        )
        teachModels[name] = model
        return model
    }
}
