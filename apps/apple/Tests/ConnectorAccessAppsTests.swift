import Foundation
import PalConnect
import PalProtocol
import Synchronization
import Testing

@testable import Pal

private struct Answers {
    var allowed = false
    var refuses = false
    var listFails = false
    var signIn = "gateway"
}

private final class AppsGateway: ConnectRPC {
    private let state: Mutex<Answers>
    private let sent = Mutex<[JSONValue]>([])

    init(refuses: Bool = false, listFails: Bool = false, signIn: String = "gateway") {
        state = Mutex(Answers(refuses: refuses, listFails: listFails, signIn: signIn))
    }

    var writes: [JSONValue] { sent.withLock { $0 } }

    func recover() { state.withLock { $0.listFails = false } }

    func call(_ method: String, _ params: JSONValue) async throws -> JSONValue {
        let now = state.withLock { $0 }
        switch method {
        case "connectors.catalog":
            return ["connectors": [[
                "slug": "notion", "name": "Notion", "category": "Docs and files", "method": "mcp_oauth", "status": "connected",
                "sign_in": .string(now.signIn), "allowed": .bool(now.allowed),
            ]]]
        case "mcp.catalog", "mcp.servers.list":
            return ["servers": []]
        case "connectors.access.get":
            if now.listFails { throw ConnectAppsError.failed }
            return Self.grants(allowed: now.allowed)
        case "connectors.access.set":
            sent.withLock { $0.append(params) }
            if now.refuses { throw ConnectAppsError.failed }
            let allowed = params["allowed"] == true
            state.withLock { $0.allowed = allowed }
            return Self.grants(allowed: allowed)
        default:
            throw ConnectAppsError.unavailable
        }
    }

    private static func grants(allowed: Bool) -> JSONValue {
        [
            "readable": true, "connector": "notion", "name": "Notion", "connected": true,
            "bots": [["bot": "setup-route-tests", "name": "Juno", "allowed": .bool(allowed), "all_apps": false]],
        ]
    }
}

@Suite("Apps page permission", .serialized)
@MainActor
struct ConnectorAccessAppsTests {
    private let bot = "setup-route-tests"

    private func page(_ gateway: AppsGateway) async throws -> ConnectAppsModel {
        let model = try setupRouteModel([], rpc: gateway)
        await model.reload()
        return model
    }

    private func app(_ model: ConnectAppsModel) throws -> ConnectApp {
        try #require(model.catalog.apps.first { $0.id == "connector:notion" })
    }

    @Test func anAppTheBotMayNotUseIsListedUnderAddAppsAlone() async throws {
        let model = try await page(AppsGateway())
        #expect(model.workbench.unpermitted.map(\.app.id) == ["connector:notion"])
        #expect(!model.workbench.sections.flatMap(\.entries).contains { $0.app.id == "connector:notion" })
        #expect(model.workbench.desk.isEmpty)
    }

    @Test func allowingTheAppMovesItToWhatTheBotIsUsing() async throws {
        let gateway = AppsGateway()
        let model = try await page(gateway)
        await model.allow(try app(model))
        #expect(gateway.writes == [["connector": "notion", "bot": .string(bot), "allowed": true]])
        #expect(model.workbench.desk.map(\.app.id) == ["connector:notion"])
        #expect(model.workbench.unpermitted.isEmpty)
    }

    @Test(arguments: ["gateway", "device"])
    func aRefusedAllowSaysSoAndKeepsTheAppUnderAddApps(signIn: String) async throws {
        let model = try await page(AppsGateway(refuses: true, signIn: signIn))
        await model.allow(try app(model))
        let row = try #require(model.workbench.unpermitted.first?.row)
        let said = signIn == "device" ? row.note : model.notice?.message
        #expect(said == "Couldn't allow Notion. Try again.")
        #expect(model.workbench.desk.isEmpty)
    }

    @Test func aBotSwitchThatIsAcceptedUpdatesTheRowAndThePage() async throws {
        let gateway = AppsGateway()
        let model = try await page(gateway)
        let grants = ConnectorGrantsModel(service: model.access, connector: "notion")
        await grants.load()
        await model.setAccess(true, bot: bot, in: grants)
        #expect(grants.grants?.bots.map(\.allowed) == [true])
        #expect(!grants.saveFailed)
        #expect(model.workbench.desk.map(\.app.id) == ["connector:notion"])
    }

    @Test func aBotListThatCannotLoadSaysSoAndCanBeRetried() async throws {
        let gateway = AppsGateway(listFails: true)
        let model = try await page(gateway)
        let grants = ConnectorGrantsModel(service: model.access, connector: "notion")
        await grants.load()
        #expect(grants.loadFailed)
        gateway.recover()
        await grants.load()
        #expect(!grants.loadFailed)
        #expect(grants.shownBots.map(\.name) == ["Juno"])
    }
}
