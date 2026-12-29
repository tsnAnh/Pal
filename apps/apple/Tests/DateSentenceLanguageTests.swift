import Foundation
import PalProtocol
import PalReport
import PalSettings
import Testing

@testable import Pal

@Suite("Sentences about dates and time follow the device language")
struct DateSentenceLanguageTests {
    private let now = Date(timeIntervalSince1970: 1_800_000_000)
    private let inThreeDays = Date(timeIntervalSince1970: 1_800_000_000 + 3 * 86_400 + 60)
    private let inTwoHours = Date(timeIntervalSince1970: 1_800_000_000 + 2 * 3600 + 60)

    private func strings(_ language: String) throws -> Bundle {
        try #require(Bundle.main.url(forResource: language, withExtension: "lproj").flatMap { Bundle(url: $0) })
    }

    @Test(arguments: [
        ("vi", ["Đặt lại sau 3 ngày", "Sắp đặt lại", "Chi tiêu 30 ngày qua", "2 phút gần nhất, 1 sự kiện, 41 KB"]),
        ("en", ["Resets in 3 days", "Resets soon", "Spend, last 30 days", "Last 2 minutes, 1 event, 41 KB"]),
    ])
    func usageAndReportLines(language: String, lines: [String]) throws {
        let bundle = try strings(language)
        let spend: JSONValue = ["period_days": 30, "input_tokens": 0, "output_tokens": 0]
        #expect([
            UsageClock.resetText(until: inThreeDays, now: now, bundle: bundle),
            UsageClock.resetText(until: now, now: now, bundle: bundle),
            UsageSpend(try spend.decoded(as: SettingsWire.Spend.self)).title(bundle: bundle),
            ReportPreview.summaryLabel(windowSeconds: 120, events: 1, kilobytes: 41, bundle: bundle),
        ] == lines)
    }

    @Test(arguments: [
        ("vi", ["Bạn đã dùng 80% hạn mức tuần.", "Hạn mức đặt lại sau 2 giờ.", "Hạn mức tuần"]),
        ("en", ["You're at 80% of your weekly usage limit.", "It resets in 2 hours.", "Weekly usage limit"]),
    ])
    func theUsageNotice(language: String, lines: [String]) throws {
        let bundle = try strings(language)
        let window = SettingsWire.UsageWindow(label: "Weekly", usedPercent: 80, resetsAt: inTwoHours.formatted(.iso8601))
        let meter = UsageMeter(window: window, accountID: "a")
        let account = SettingsWire.Subscription(id: "a", provider: "p", providerLabel: "P", kind: "subscription", state: "ready", windows: [window])
        let found = try #require(UsageNotice(UsageOverview([account])))
        #expect([found.headline(bundle: bundle), found.resetLine(now: now, bundle: bundle), meter.displayTitle(bundle: bundle)] == lines)
    }

    @Test(arguments: [
        ("vi", ["Lần chạy tiếp theo X", "Đang chạy từ X", "Pal đã khởi động lại. Đang chạy từ X.", "Bắt đầu X", "Hết hạn X"]),
        ("en", ["Next run X", "Running since X", "Pal restarted. Running since X.", "Started X", "Expired X"]),
    ])
    func labelsAroundADateOrTime(language: String, lines: [String]) throws {
        let bundle = try strings(language)
        #expect([
            DateSentence.nextRun("X", bundle: bundle),
            DateSentence.runningSince("X", bundle: bundle),
            DateSentence.restarted(runningSince: "X", bundle: bundle),
            DateSentence.started("X", bundle: bundle),
            DateSentence.expired("X", bundle: bundle),
        ] == lines)
    }
}
