import Foundation
import PalConnect
import Testing

@Suite("Connect desk")
struct ConnectDeskTests {
    private func listed(_ slug: String, _ name: String, _ category: String, _ method: PalCatalogEntry.Method, _ state: ConnectAppState) -> ConnectApp {
        let entry = PalCatalogEntry(slug: slug, name: name, category: category, method: method)
        return ConnectApp(id: "connector:\(slug)", name: name, summary: "", category: category, source: .catalog(entry), state: state)
    }

    private var catalog: ConnectCatalog {
        ConnectCatalog(apps: [
            listed("github", "GitHub", "Developer tools", .mcpOAuth, .connected),
            listed("linear", "Linear", "Work management", .mcpOAuth, .needsAuthorization),
            listed("sentry", "Sentry", "Developer tools", .mcpOAuth, .disconnected),
            listed("stripe", "Stripe", "Finance", .apiKey, .needsSetup),
            listed("t3code", "T3 Code", "Developer tools", .mcpOAuth, .connected),
            listed("slack", "Slack", "Communication", .botApp, .disconnected),
        ])
    }

    private func id(_ slug: String) -> String { "connector:\(slug)" }

    private struct Scenario: Sendable {
        let name: String
        let context: ConnectDeskContext
        let desk: [String]
        let needsSignIn: Int
    }

    private var scenarios: [Scenario] {
        let base = ConnectDeskContext(botName: "Pal")
        var unreachable = base
        unreachable.t3Reach = .unreachable
        var tokenRefused = base
        tokenRefused.t3Reach = .needsSignIn
        var reachable = base
        reachable.t3Reach = .reachable
        var slackLive = base
        slackLive.bot = .installed(summary: "Pal is live in Acme")
        var slackStale = base
        slackStale.bot = .needsReinstall(summary: "Needs reinstall")
        var slackLoading = base
        slackLoading.bot = .notInstalled
        var busyConnected = base
        busyConnected.busy = ["connector:github"]
        var busyDisconnected = base
        busyDisconnected.busy = ["connector:sentry"]
        var failed = base
        failed.failures = ["connector:sentry": "Couldn't connect Sentry. Try again."]
        let plain = ["github", "linear", "t3code"]
        return [
            Scenario(name: "raw states only", context: base, desk: plain, needsSignIn: 1),
            Scenario(name: "T3 Code reachable", context: reachable, desk: plain, needsSignIn: 1),
            Scenario(name: "T3 Code unreachable asks for a sign-in", context: unreachable, desk: plain, needsSignIn: 2),
            Scenario(name: "T3 Code refused asks for a sign-in", context: tokenRefused, desk: plain, needsSignIn: 2),
            Scenario(name: "Slack live puts the bot app on the desk", context: slackLive, desk: plain + ["slack"], needsSignIn: 1),
            Scenario(name: "Slack needing a reinstall is on the desk and needs attention", context: slackStale, desk: plain + ["slack"], needsSignIn: 2),
            Scenario(name: "Slack not added stays off the desk", context: slackLoading, desk: plain, needsSignIn: 1),
            Scenario(name: "a busy connected app stays on the desk", context: busyConnected, desk: plain, needsSignIn: 1),
            Scenario(name: "a busy unconnected app stays off the desk", context: busyDisconnected, desk: plain, needsSignIn: 1),
            Scenario(name: "a failed connect does not put an app on the desk", context: failed, desk: plain, needsSignIn: 1),
        ]
    }

    @Test func theSettingsTileCountsTheAppsTheDeskShowsAndTheSignInsItTags() {
        for scenario in scenarios {
            let entries = ConnectDesk.entries(in: catalog, context: scenario.context)
            let desk = ConnectDesk.onDesk(entries)
            let summary = ConnectDeskSummary(catalog: catalog, context: scenario.context)
            #expect(desk.map(\.id) == scenario.desk.map(id), Comment(rawValue: scenario.name))
            #expect(summary.onDesk == desk.count, Comment(rawValue: scenario.name))
            #expect(summary.onDesk == scenario.desk.count, Comment(rawValue: scenario.name))
            #expect(summary.needsSignIn == scenario.needsSignIn, Comment(rawValue: scenario.name))
            #expect(summary.needsSignIn == desk.filter(\.row.needsSignIn).count, Comment(rawValue: scenario.name))
            #expect(summary.logos.map(\.id) == desk.prefix(3).map(\.app.id), Comment(rawValue: scenario.name))
        }
    }

    @Test func theDeskAndTheShelvesPartitionTheCatalog() {
        for scenario in scenarios {
            let entries = ConnectDesk.entries(in: catalog, context: scenario.context)
            let shelves = ConnectAppsLayout.sections(
                rows: entries.map(\.row), categories: catalog.categories, chip: .all, isSearching: false, device: (title: "This device", count: 0)
            )
            let shelved = shelves.flatMap(\.rows).map(\.id)
            let desk = ConnectDesk.onDesk(entries).map(\.id)
            #expect(Set(shelved).isDisjoint(with: desk), Comment(rawValue: scenario.name))
            #expect(Set(shelved).union(desk) == Set(catalog.apps.map(\.id)), Comment(rawValue: scenario.name))
        }
    }

    @Test func anEmptyCatalogHasAnEmptyDesk() {
        let summary = ConnectDeskSummary(catalog: ConnectCatalog(), context: ConnectDeskContext(botName: "Pal"))
        #expect(summary.onDesk == 0)
        #expect(summary.needsSignIn == 0)
        #expect(summary.logos.isEmpty)
    }

    @Test func theLogosAreTheFirstThreeDeskAppsInCatalogOrder() {
        var context = ConnectDeskContext(botName: "Pal")
        context.bot = .installed(summary: "Pal is live in Acme")
        let summary = ConnectDeskSummary(catalog: catalog, context: context)
        #expect(summary.onDesk == 4)
        #expect(summary.logos.map(\.id) == ["github", "linear", "t3code"].map(id))
    }
}
