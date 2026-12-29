import Foundation
import PalConnect
import PalProtocol
import Synchronization
import Testing

@testable import Pal

private final class AccessGateway: ConnectRPC {
    private let replies: Mutex<[String: JSONValue]>
    private let seen = Mutex<[(String, JSONValue)]>([])

    init(_ replies: [String: JSONValue]) {
        self.replies = Mutex(replies)
    }

    var calls: [(String, JSONValue)] { seen.withLock { $0 } }

    func call(_ method: String, _ params: JSONValue) async throws -> JSONValue {
        seen.withLock { $0.append((method, params)) }
        guard let reply = replies.withLock({ $0[method] }) else { throw ConnectAppsError.failed }
        return reply
    }
}

@MainActor
@Suite("App permissions settings")
struct ConnectorAccessSettingsTests {
    private let surfaces = SurfaceCache(
        store: CacheStore(root: FileManager.default.temporaryDirectory.appending(path: UUID().uuidString)), account: { "test|me" }
    )

    private static func row(_ bot: String, all: Bool, allowed: Int) -> JSONValue {
        ["bot": .string(bot), "name": .string(bot.capitalized), "all_apps": .bool(all), "allowed_count": .int(allowed), "connected_count": 9]
    }

    private static let listed: JSONValue = [
        "readable": true, "bots": [row("default", all: false, allowed: 3), row("infra", all: true, allowed: 9), row("chi", all: false, allowed: 0)],
    ]

    private func model(_ gateway: AccessGateway) -> ConnectorAccessModel {
        ConnectorAccessModel(service: ConnectorAccessService(rpc: gateway), surfaces: surfaces)
    }

    @Test func thePageListsEachBotWithWhatItMayUse() async {
        let page = model(AccessGateway(["connectors.access.bots": Self.listed]))
        #expect(page.phase == .loading)
        await page.load()
        #expect(page.phase == .loaded)
        #expect(page.bots.map(\.summary) == ["3 of 9 apps", "All apps", "No apps yet"])
    }

    @Test func aLaterOpenShowsTheSavedCopyWhenTheGatewayCannotAnswer() async {
        await model(AccessGateway(["connectors.access.bots": Self.listed])).load()
        let later = model(AccessGateway([:]))
        await later.load()
        #expect(later.phase == .loaded)
        #expect(later.bots.map(\.bot) == ["default", "infra", "chi"])
    }

    @Test func withNothingSavedAFailedLoadCanBeRetried() async {
        let page = model(AccessGateway([:]))
        await page.load()
        #expect(page.phase == .failed)
    }

    @Test func turningAllAppsOnSendsTheSwitchAndARefusedOneRollsBack() async {
        let gateway = AccessGateway([
            "connectors.access.bots": Self.listed, "connectors.access.bots.set_all": Self.row("default", all: true, allowed: 9),
        ])
        let page = model(gateway)
        await page.load()
        await page.setAllApps(true, bot: "default")
        #expect(page.bots.first?.summary == "All apps")
        #expect(gateway.calls.last?.1 == ["bot": "default", "all_apps": true])

        let refusing = model(AccessGateway(["connectors.access.bots": Self.listed]))
        await refusing.load()
        await refusing.setAllApps(true, bot: "chi")
        #expect(refusing.bots.last?.allApps == false)
        #expect(refusing.saveFailed)
    }

    @Test func anAppsPageShowsFourBotsUntilAskedForAllAndRollsARefusedSwitchBack() async {
        let grants: [JSONValue] = ["default", "infra", "chi", "memo", "shorts"].map {
            ["bot": .string($0), "name": .string($0), "allowed": false, "all_apps": false]
        }
        let page = ConnectorGrantsModel(
            service: ConnectorAccessService(rpc: AccessGateway([
                "connectors.access.get": [
                    "readable": true, "connector": "notion", "name": "Notion", "connected": true, "bots": .array(grants),
                ],
            ])),
            connector: "notion"
        )
        await page.load()
        #expect(page.shownBots.count == 4 && page.hidesBots)
        page.showsAll = true
        #expect(page.shownBots.count == 5 && !page.hidesBots)
        #expect(await page.setAllowed(true, bot: "chi") == false)
        #expect(page.shownBots[2].allowed == false && page.saveFailed)
    }

    @Test func thePageIsListedOnlyWhenTheGatewaySupportsIt() {
        var availability = SettingsAvailability(notificationsOn: true, codemodeSupported: true, connectorAccessSupported: false)
        #expect(!SettingsDestination.appAccess.isAvailable(availability))
        availability.connectorAccessSupported = true
        for platform in SettingsPlatform.allCases {
            #expect(SettingsDestination.appAccess.isOffered(on: platform, availability))
        }
    }

    @Test func aBotRowOpensThatBotsAppsPage() {
        #expect(AppsRequest.page(ofBot: "default") == AppsRequest(profile: nil))
        #expect(AppsRequest.page(ofBot: "infra") == AppsRequest(profile: "infra"))
    }
}
