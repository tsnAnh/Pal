import Foundation
import PalProtocol
import PalSettings
import Testing

@Suite("Bot Computer disk space")
struct ComputerDiskSpaceTests {
    private static let english = Locale(identifier: "en_US")

    private func summary(free: Int, total: Int, used: Int = 40, level: String = "normal") throws -> ComputerSummary {
        let disk = #""disk":{"level":"\#(level)","free_mb":\#(free),"total_mb":\#(total),"used_pct":\#(used)}"#
        let json = #"{\#(disk),"supported":true,"installed":true,"running":false}"#
        return ComputerSummary(try SettingsWire.decoder.decode(SettingsWire.DisplayStatus.self, from: Data(json.utf8)))
    }

    private func text(free: Int, total: Int, locale: Locale = ComputerDiskSpaceTests.english) throws -> String? {
        try summary(free: free, total: total).space?.freeText(locale: locale)
    }

    @Test func wholeGigabytesReadAsFreeOfTotal() throws {
        #expect(try text(free: 31 * 1024, total: 50 * 1024) == "31 GB free of 50 GB")
    }

    @Test func smallFreeSpaceKeepsATenthAndRoundsDown() throws {
        #expect(try text(free: 3482, total: 50 * 1024) == "3.4 GB free of 50 GB")
        #expect(try text(free: 10 * 1024 - 1, total: 50 * 1024) == "9.9 GB free of 50 GB")
    }

    @Test func largeFreeSpaceDropsTheFractionAndRoundsDown() throws {
        #expect(try text(free: 31 * 1024 + 1000, total: 50 * 1024) == "31 GB free of 50 GB")
    }

    @Test func totalRoundsToTheNearestUnit() throws {
        #expect(try text(free: 1024, total: 50 * 1024 + 600) == "1 GB free of 51 GB")
        #expect(try text(free: 1024, total: 50 * 1024 + 500) == "1 GB free of 50 GB")
        #expect(try text(free: 1024, total: 51 * 1024 - 100) == "1 GB free of 51 GB")
    }

    @Test func belowOneGigabyteReadsInMegabytes() throws {
        #expect(try text(free: 512, total: 50 * 1024) == "512 MB free of 50 GB")
        #expect(try text(free: 0, total: 50 * 1024) == "0 MB free of 50 GB")
        #expect(try text(free: 1023, total: 1023) == "1,023 MB free of 1,023 MB")
    }

    @Test func terabytesTakeOverAtOneThousandTwentyFourGigabytes() throws {
        #expect(try text(free: 1024 * 1024 + 512 * 1024, total: 2 * 1024 * 1024) == "1.5 TB free of 2 TB")
        #expect(try text(free: 1023 * 1024, total: 1024 * 1024) == "1,023 GB free of 1 TB")
    }

    @Test func freeEqualToTotalIsAllowed() throws {
        #expect(try text(free: 2048, total: 2048) == "2 GB free of 2 GB")
    }

    @Test func numbersFollowTheLocale() throws {
        #expect(try text(free: 3482, total: 50 * 1024, locale: Locale(identifier: "de_DE")) == "3,4 GB free of 50 GB")
    }

    @Test func absurdlyLargeValuesStillFormat() throws {
        let value = try #require(try text(free: Int.max, total: Int.max))
        #expect(value.contains("TB"))
    }

    @Test func numbersThatCannotBeTrustedAreNotShown() throws {
        #expect(try summary(free: 10, total: 0).space == nil)
        #expect(try summary(free: -1, total: 100).space == nil)
        #expect(try summary(free: 101, total: 100).space == nil)
        #expect(try summary(free: -5, total: -10).space == nil)
    }

    @Test func untrustworthyNumbersKeepTheLevelWord() throws {
        let bad = try summary(free: 5, total: 0, level: "critical")
        #expect(bad.space == nil)
        #expect(bad.disk == .critical)
    }

    @Test func aMissingDiskShowsNoNumbers() throws {
        let json = #"{"supported":false,"installed":false,"running":false}"#
        let status = try SettingsWire.decoder.decode(SettingsWire.DisplayStatus.self, from: Data(json.utf8))
        let missing = ComputerSummary(status)
        #expect(missing.space == nil)
        #expect(missing.disk == .unknown)
    }

    @Test func usedPercentIsClampedForTheMeter() throws {
        #expect(try summary(free: 10, total: 100, used: 38).space?.usedFraction == 0.38)
        #expect(try summary(free: 10, total: 100, used: 140).space?.usedFraction == 1)
        #expect(try summary(free: 10, total: 100, used: -7).space?.usedFraction == 0)
    }

    @Test func resetAnswerKeepsTheSameNumbers() throws {
        let json = #"{"disk":{"level":"low","free_mb":4096,"total_mb":51200,"used_pct":92},"supported":true,"running":false,"reset":[]}"#
        let reset = try SettingsWire.decoder.decode(SettingsWire.DisplayReset.self, from: Data(json.utf8))
        let summary = ComputerSummary(reset)
        #expect(summary.disk == .low)
        #expect(summary.space?.freeText(locale: Self.english) == "4 GB free of 50 GB")
    }
}
