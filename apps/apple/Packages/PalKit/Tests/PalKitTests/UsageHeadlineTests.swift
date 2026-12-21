import Foundation
import PalProtocol
import PalSettings
import Testing

@Suite("Usage headline and badge")
struct UsageHeadlineTests {
    private static func window(_ label: String, _ percent: Double, scope: String? = nil) -> SettingsWire.UsageWindow {
        SettingsWire.UsageWindow(label: label, usedPercent: percent, scope: scope)
    }

    private static func subscription(
        _ id: String, provider: String = "p", kind: String = "subscription", state: String = "ready",
        windows: [SettingsWire.UsageWindow] = []
    ) -> SettingsWire.Subscription {
        SettingsWire.Subscription(id: id, provider: provider, providerLabel: id.capitalized, kind: kind, state: state, windows: windows)
    }

    @Test func providerSurvivesTheWireAndACodableRoundTrip() throws {
        let overview = UsageOverview([Self.subscription("a", provider: "openai-codex")])
        #expect(overview.accounts[0].provider == "openai-codex")
        let decoded = try JSONDecoder().decode(UsageOverview.self, from: JSONEncoder().encode(overview))
        #expect(decoded.accounts[0].provider == "openai-codex")
    }

    @Test func headlineAccountAndMeterComeFromTheSameAccount() throws {
        let overview = UsageOverview([
            Self.subscription("claude", windows: [Self.window("Session", 34), Self.window("Weekly", 60)]),
            Self.subscription("gpt", windows: [Self.window("Session", 41)]),
        ])
        let source = try #require(overview.headlineSource)
        #expect(source.account.id == "claude")
        #expect(source.meter.title == "Weekly usage limit")
        #expect(overview.headlinePercent == 60)
    }

    @Test func headlineSkipsModelScopedWindowsAndApiKeyAccounts() throws {
        let overview = UsageOverview([
            Self.subscription("scoped", windows: [Self.window("Premium", 99, scope: "model"), Self.window("Chat", 10)]),
            Self.subscription("api", kind: "api_key", windows: [Self.window("Weekly", 95)]),
        ])
        let source = try #require(overview.headlineSource)
        #expect(source.account.id == "scoped")
        #expect(source.meter.usedPercent == 10)
    }

    @Test func headlineIsAbsentWithoutASubscriptionWindow() {
        #expect(UsageOverview([]).headlineSource == nil)
        let apiKeyOnly = UsageOverview([Self.subscription("api", kind: "api_key", windows: [Self.window("Weekly", 50)])])
        #expect(apiKeyOnly.headlineSource == nil)
        #expect(UsageOverview([Self.subscription("quiet")]).headlineSource == nil)
        #expect(UsageOverview([Self.subscription("only-model", windows: [Self.window("Premium", 80, scope: "model")])]).headlineSource == nil)
    }

    @Test func tiedAccountsKeepTheFirst() throws {
        let overview = UsageOverview([
            Self.subscription("first", windows: [Self.window("Weekly", 40)]),
            Self.subscription("second", windows: [Self.window("Weekly", 40)]),
        ])
        #expect(try #require(overview.headlineSource).account.id == "first")
    }

    @Test(arguments: [
        ("subscription", "ready", UsageAccount.Badge.subscription),
        ("subscription", "unknown", .subscription),
        ("subscription", "limited", .limitReached),
        ("api_key", "limited", .limitReached),
        ("api_key", "ready", .billedByUsage),
        ("api_key", "unknown", .billedByUsage),
    ])
    func badgeFollowsKindAndStanding(kind: String, state: String, expected: UsageAccount.Badge) {
        #expect(UsageAccount(Self.subscription("a", kind: kind, state: state)).badge == expected)
    }

    @Test func unavailableApiKeyAccountsCarryNoBadge() {
        #expect(UsageAccount(Self.subscription("a", kind: "api_key", state: "unavailable")).badge == nil)
    }
}
