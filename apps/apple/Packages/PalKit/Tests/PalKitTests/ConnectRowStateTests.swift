import Foundation
import PalConnect
import Testing

@Suite("Connect row state")
struct ConnectRowStateTests {
    func app(
        _ id: String, category: String = "Developer tools", summary: String = "", state: ConnectAppState = .disconnected, auth: String? = nil
    ) -> ConnectApp {
        ConnectApp(
            id: id, name: id.capitalized, summary: summary, category: category, source: .mcp(name: id, requires: []), state: state, authReason: auth
        )
    }

    @Test(arguments: [
        (ConnectRowInput(connection: .disconnected), ConnectRowState.connect),
        (ConnectRowInput(connection: .connected), .connected),
        (ConnectRowInput(connection: .disconnected, needsGuidedSetup: true, hasSetupFlow: true), .setUp),
        (ConnectRowInput(connection: .needsSetup, hasSetupFlow: true), .setUp),
        (ConnectRowInput(connection: .needsSetup), .unavailable),
        (ConnectRowInput(connection: .needsAuthorization, authReason: "  Token revoked "), .needsAttention(reason: "Token revoked")),
        (ConnectRowInput(connection: .needsAuthorization), .needsAttention(reason: "Sign-in expired")),
        (ConnectRowInput(connection: .connected, isBusy: true), .waiting(reason: "Working…")),
        (ConnectRowInput(connection: .disconnected, bot: .notInstalled), .setUp),
        (ConnectRowInput(connection: .disconnected, bot: .installed(summary: "2 bots")), .connected),
        (ConnectRowInput(connection: .disconnected, bot: .needsReinstall(summary: "Needs reinstall")), .needsAttention(reason: "Needs reinstall")),
    ])
    func everyConnectorLandsInExactlyOneState(input: ConnectRowInput, expected: ConnectRowState) {
        #expect(ConnectRowState.resolve(input) == expected)
    }

    @Test func eachStateOffersOneActionTitleOrNone() {
        #expect(ConnectRowState.connect.actionTitle == "Connect")
        #expect(ConnectRowState.setUp.actionTitle == "Set up")
        #expect(ConnectRowState.connected.actionTitle == "Connected")
        #expect(ConnectRowState.needsAttention(reason: "x").actionTitle == "Reconnect")
        #expect(ConnectRowState.waiting(reason: "x").actionTitle == nil)
        #expect(ConnectRowState.unavailable.actionTitle == nil)
    }

    @Test func aRowReadsTheStateWordsOfTheMockup() {
        let linear = app("linear", state: .needsAuthorization, auth: "Sign-in expired")
        let row = ConnectListRow(app: linear, state: ConnectRowState.resolve(ConnectRowInput(app: linear)))
        #expect(row.state == .needsAttention(reason: "Sign-in expired"))
        #expect(row.summary == "Sign-in expired")
        #expect(row.hasProblem)

        let figma = app("figma")
        #expect(ConnectListRow(app: figma, state: .setUp).summary == "One-time setup, about 5 minutes")
        #expect(ConnectListRow(app: figma, state: .setUp, botSummary: "Per bot · one-time setup").summary == "Per bot · one-time setup")
        #expect(ConnectListRow(app: figma, state: .connect).summary == "Sign in with your account")
        #expect(ConnectListRow(app: figma, state: .connected).summary == "Connected")
        #expect(ConnectListRow(app: figma, state: .unavailable).summary == "Not available yet")
    }

    @Test func aCatalogWarningStaysVisibleAndAFailedAttemptTakesPriority() {
        let risky = app("risky", summary: "Not verified: may not connect")
        #expect(ConnectListRow(app: risky, state: .connect).summary == "Not verified: may not connect")
        let failed = ConnectListRow(app: risky, state: .connect, problem: "Sign-in was cancelled.")
        #expect(failed.summary == "Sign-in was cancelled.")
        #expect(failed.hasProblem)
        #expect(!ConnectListRow(app: risky, state: .connect).hasProblem)
    }

    @Test func aCardShowsTheCatalogDescriptionAndOnlyAProblemOrAMissingActionReplacesIt() {
        let entry = PalCatalogEntry(slug: "linear", name: "Linear", category: "Work management", method: .mcpOAuth, description: "Search and update issues.")
        let catalogApp = ConnectApp(
            id: "connector:linear", name: "Linear", summary: "Not verified: may not connect", category: "Work management",
            source: .catalog(entry), state: .disconnected
        )
        #expect(ConnectListRow(app: catalogApp, state: .connect).cardLine == "Search and update issues.")
        #expect(ConnectListRow(app: catalogApp, state: .connect, problem: "Sign-in was cancelled.").cardLine == "Sign-in was cancelled.")
        #expect(ConnectListRow(app: catalogApp, state: .unavailable).cardLine == "Not verified: may not connect")
        #expect(ConnectListRow(app: catalogApp, state: .connected).cardLine == "Search and update issues.")
        let acme = CustomConnectorInfo(name: "acme", url: "https://acme.example/mcp")
        let custom = ConnectApp(id: "custom:acme", name: "Acme", summary: "x", category: "Custom", source: .custom(acme), state: .connected)
        #expect(ConnectListRow(app: custom, state: .connected).cardLine == "Custom connector")
        let google = ConnectApp(
            id: GoogleWorkspaceCatalog.appID, name: GoogleWorkspaceCatalog.name, summary: "", category: "Docs and files",
            source: .googleWorkspace, state: .disconnected
        )
        #expect(ConnectListRow(app: google, state: .connect).cardLine == GoogleWorkspaceCatalog.summary)
    }

    @Test func aCardWithoutACatalogDescriptionFallsBackToTheSummary() {
        let entry = PalCatalogEntry(slug: "bare", name: "Bare", method: .mcpOAuth)
        let bare = ConnectApp(id: "connector:bare", name: "Bare", summary: "Needs setup", category: "Other", source: .catalog(entry), state: .disconnected)
        #expect(ConnectListRow(app: bare, state: .connect).cardLine == "Needs setup")
    }

    @Test func aReconnectingAppStaysOnTheDeskAndAnUnconnectedOneDoesNot() {
        func row(_ app: ConnectApp, _ state: ConnectRowState) -> ConnectListRow { ConnectListRow(app: app, state: state) }
        let expired = app("linear", category: "Work management", state: .needsAuthorization)
        let fresh = app("figma", category: "Design and web", state: .disconnected)
        #expect(row(expired, .waiting(reason: "Working…")).isOnDesk)
        #expect(!row(fresh, .waiting(reason: "Working…")).isOnDesk)
        #expect(row(expired, .needsAttention(reason: "Sign-in expired")).isOnDesk)
        #expect(row(expired, .needsAttention(reason: "Sign-in expired")).needsSignIn)
        #expect(!row(fresh, .connect).isOnDesk)
        #expect(!row(fresh, .setUp).isOnDesk)
    }

    @Test func theNeedsSignInCountIsTheAppsWhoseSignInExpired() {
        let catalog = ConnectCatalog(apps: [
            app("linear", category: "Work management", state: .needsAuthorization), app("sentry", category: "Developer tools", state: .needsAuthorization),
            app("github", category: "Developer tools", state: .connected), app("figma", category: "Design and web", state: .disconnected),
        ])
        #expect(catalog.needsSignInCount == 2)
        #expect(ConnectCatalog().needsSignInCount == 0)
    }
}
