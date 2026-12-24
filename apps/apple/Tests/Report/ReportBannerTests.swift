import Foundation
import PalBlackBox
import PalProtocol
import PalReport
import Testing

@testable import Pal

@MainActor
@Suite("Report banners")
struct ReportBannerTests {
    private func owner(_ harness: ReportHarness, lifetime: Duration = .seconds(30)) async -> ReportCenter {
        harness.capture = ReportTestImage.capture(maskRects: [ReportTestImage.upperRegion], hasTranscript: true, onChatRoute: true)
        harness.bannerLifetime = lifetime
        return await harness.ownerCenter()
    }

    @Test func aSystemScreenshotShowsAPillWithACoveredThumbnailThatExpires() async throws {
        try await ReportHarness.run { harness in
            let center = await owner(harness, lifetime: .milliseconds(80))
            await center.screenshotTaken()
            guard case .screenshot(let pill)? = center.banner else {
                Issue.record("expected the screenshot pill")
                return
            }
            let thumbnail = try #require(pill.thumbnail)
            let read = try ReportTestImage.recognized(thumbnail)
            #expect(!read.contains(ReportTestImage.normalized(ReportPlant.chatLine)))
            #expect(await ReportHarness.eventually { center.banner == nil })
        }
    }

    @Test func dismissingThePillHidesItAndNothingIsSent() async throws {
        try await ReportHarness.run { harness in
            let center = await owner(harness)
            await center.screenshotTaken()
            #expect(center.banner != nil)
            center.dismissBanner()
            #expect(center.banner == nil)
            #expect(harness.sentParams().isEmpty)
            #expect(center.reports.isEmpty)
        }
    }

    @Test func tappingThePillOpensTheFormWithThatScreenshot() async throws {
        try await ReportHarness.run { harness in
            let center = await owner(harness)
            await center.screenshotTaken()
            harness.capture = nil
            center.openPillReport()
            let form = try #require(center.activeForm)
            #expect(form.hasCapture)
            #expect(center.banner == nil)
        }
    }

    @Test func aSecondScreenshotReplacesThePill() async throws {
        try await ReportHarness.run { harness in
            let center = await owner(harness)
            await center.screenshotTaken()
            let first = center.banner
            await center.screenshotTaken()
            #expect(center.banner != nil)
            #expect(center.banner != first)
        }
    }

    @Test func aScreenshotWithNothingToCaptureShowsNoPill() async throws {
        try await ReportHarness.run { harness in
            let center = await owner(harness)
            harness.capture = nil
            await center.screenshotTaken()
            #expect(center.banner == nil)
        }
    }

    @Test func offeringACrashShowsThePillAndSkipDismissesIt() async throws {
        try await ReportHarness.run { harness in
            let center = await owner(harness)
            center.offerCrash()
            #expect(center.banner == .crash)
            center.skipCrash()
            #expect(center.banner == nil)
            #expect(harness.sentParams().isEmpty)
            #expect(center.reports.isEmpty)
        }
    }

    @Test func sendingTheCrashReportQueuesItWithTheCrashKeyAndNoScreenshotOrChat() async throws {
        try await ReportHarness.run { harness in
            harness.saved = ReportPlantedBox.snapshot(extraConnections: 3)
            let center = await owner(harness)
            center.offerCrash()
            await center.sendCrashReport()
            #expect(center.banner == nil)
            let params = try #require(harness.sentParams().last)
            #expect(params["sentence"]?.stringValue == "Pal quit unexpectedly.")
            #expect(params["screenshot"] == nil)
            #expect(params["include_chat"]?.boolValue == false)
            let problem = try #require(params["problem"])
            #expect(problem["source"]?.stringValue == "app")
            #expect(problem["method"]?.stringValue == "crash")
            #expect(problem["reason"]?.stringValue == "quit_unexpectedly")
            let body = try #require(params["black_box"]?["body"]?.stringValue)
            let recorded = try BlackBoxSnapshot.decode(Data(body.utf8))
            #expect(recorded.entries.count == harness.saved?.entries.count)
            #expect(!ReportHarness.json(params).contains(ReportPlant.chatLine))
        }
    }

    @Test func withoutASavedRecordingTheCrashReportUsesTheLiveOne() async throws {
        try await ReportHarness.run { harness in
            harness.saved = nil
            let center = await owner(harness)
            center.offerCrash()
            await center.sendCrashReport()
            let params = try #require(harness.sentParams().last)
            let body = try #require(params["black_box"]?["body"]?.stringValue)
            let recorded = try BlackBoxSnapshot.decode(Data(body.utf8))
            #expect(recorded.entries.count == harness.snapshot.entries.count)
        }
    }

    @Test func aCrashReportOfflineWaitsOnTheDeviceAndGoesLater() async throws {
        try await ReportHarness.run { harness in
            let center = await owner(harness)
            harness.live = false
            center.offerCrash()
            await center.sendCrashReport()
            #expect(harness.sentParams().isEmpty)
            #expect(center.reports.first?.delivery == .waiting)
            harness.live = true
            await center.refresh()
            #expect(harness.sentParams().count == 1)
        }
    }
}
