import Foundation
import PalProtocol
import PalSettings
import Testing

@Suite("Settings tile values")
struct SettingsTileValuesTests {
    @Test func usageStaysNeutralBelowTheFirstThreshold() {
        #expect(UsageMeterLevel(percent: 0) == .neutral)
        #expect(UsageMeterLevel(percent: 74.9) == .neutral)
    }

    @Test func usageTurnsWarningAtSeventyFiveAndCriticalAtNinety() {
        #expect(UsageMeterLevel(percent: 75) == .warning)
        #expect(UsageMeterLevel(percent: 89.99) == .warning)
        #expect(UsageMeterLevel(percent: 90) == .critical)
        #expect(UsageMeterLevel(percent: 100) == .critical)
    }

    @Test func usageThresholdsFollowTheUsageNoticeSteps() {
        #expect(UsageNotice.thresholds == [UsageNotice.warningStep, UsageNotice.criticalStep, UsageNotice.limitStep])
    }

    @Test func usageClampsOutOfRangeAndNonFinitePercents() {
        #expect(UsageTileSummary(percent: 140).percent == 100)
        #expect(UsageTileSummary(percent: -5).percent == 0)
        #expect(UsageTileSummary(percent: .nan).percent == 0)
        #expect(UsageTileSummary(percent: .infinity).percent == 0)
    }

    @Test func usageReadsLimitReachedOnlyAtOneHundred() {
        #expect(UsageTileSummary(percent: 99.4).isLimitReached == false)
        #expect(UsageTileSummary(percent: 100).isLimitReached)
        #expect(UsageTileSummary(percent: 100).text == "Limit reached")
        #expect(UsageTileSummary(percent: 60).text == "60% used")
    }

    @Test func anOverviewWithoutAMeterHasNoUsageTile() {
        #expect(UsageTileSummary(UsageOverview([])) == nil)
    }

    private func entry(_ kind: String) throws -> VaultEntry {
        let object = ["id": UUID().uuidString, "kind": kind, "label": "x", "backend": "local"]
        let data = try JSONSerialization.data(withJSONObject: object)
        return VaultEntry(try SettingsWire.decoder.decode(SettingsWire.VaultItem.self, from: data))
    }

    @Test func vaultCountsLoginsAndCardsAndIgnoresOtherKinds() throws {
        let summary = VaultTileSummary(entries: [try entry("login"), try entry("login"), try entry("payment"), try entry("api_key"), try entry("address")])
        #expect(summary.logins == 2)
        #expect(summary.cards == 1)
        #expect(summary.text == "2 logins, 1 card")
    }

    @Test func vaultSingularAndOneSidedTexts() throws {
        #expect(VaultTileSummary(entries: [try entry("login")]).text == "1 login")
        #expect(VaultTileSummary(entries: [try entry("payment"), try entry("payment")]).text == "2 cards")
    }

    @Test func aVaultWithNothingCountableSaysSo() throws {
        #expect(VaultTileSummary(entries: []).text == "Nothing saved yet")
        #expect(VaultTileSummary(entries: [try entry("api_key")]).text == "Nothing saved yet")
    }

    @Test func notificationsCountBotsNotSwitchedOffAndTreatUnknownAsOn() {
        let summary = NotificationsTileSummary(botNames: ["a", "b", "c"], flags: ["a": true, "b": false])
        #expect(summary.enabled == 2)
        #expect(summary.text == "From 2 bots")
        #expect(NotificationsTileSummary(botNames: ["a"], flags: [:]).text == "From 1 bot")
        #expect(NotificationsTileSummary(botNames: [], flags: [:]).text == "No bots yet")
    }
}
