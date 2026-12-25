import Foundation
import PalProtocol
import PalReport
import Testing

@testable import Pal

@MainActor
@Suite("Report fix signal and tracking")
struct ReportFixedAndTrackTests {
    private func sentReport(_ harness: ReportHarness) async throws -> ReportCenter {
        harness.capture = ReportTestImage.capture(maskRects: [], hasTranscript: true, onChatRoute: false)
        let center = await harness.ownerCenter()
        center.beginReport()
        await center.activeForm?.send()
        return center
    }

    @Test func aReportIsFixedOnlyWhenTheServerSaysNewBuildAndTheBuildIsOnTheDevice() async throws {
        try await ReportHarness.run { harness in
            let center = try await sentReport(harness)
            harness.gateway.set(status: .found(state: "fixing"))
            harness.build = "101"
            await center.refresh()
            #expect(center.fixedReport == nil)

            harness.gateway.set(status: .found(state: "new_build"))
            harness.build = "100.1"
            await center.refresh()
            #expect(center.fixedReport == nil)

            harness.build = "101"
            #expect(center.fixedReport?.key == center.reports.first?.key)
        }
    }

    @Test func aStagedUpdateCountsAsTheBuildBeingOnTheDevice() async throws {
        try await ReportHarness.run { harness in
            let center = try await sentReport(harness)
            harness.gateway.set(status: .found(state: "new_build"))
            await center.refresh()
            #expect(center.fixedReport == nil)
            center.updateStaged = { true }
            #expect(center.fixedReport != nil)
        }
    }

    @Test func dismissingTheFixedBannerSticksAcrossLaunches() async throws {
        try await ReportHarness.run { harness in
            let center = try await sentReport(harness)
            harness.gateway.set(status: .found(state: "new_build"))
            harness.build = "101"
            await center.refresh()
            #expect(center.fixedReport != nil)
            center.dismissFixed()
            #expect(center.fixedReport == nil)

            let relaunched = harness.makeCenter()
            await relaunched.refresh()
            #expect(relaunched.fixedReport == nil)
            #expect(relaunched.reports.count == 1)
        }
    }

    @Test func theProgressStepsComeFromTheStoredReport() async throws {
        try await ReportHarness.run { harness in
            let center = try await sentReport(harness)
            harness.gateway.set(status: .found(state: "reproduced"))
            await center.refresh()
            let report = try #require(center.reports.first)
            let progress = center.progress(for: report)
            #expect(progress.steps.map(\.status) == [.done, .done, .pending, .pending])
            #expect(!progress.fixedOnDevice)
        }
    }

    @Test func connectingRefreshesStatusesAndPrunesWithoutResendingSentReports() async throws {
        try await ReportHarness.run { harness in
            let center = try await sentReport(harness)
            harness.gateway.set(status: .found(state: "received"))
            await center.refresh()
            await center.refresh()
            #expect(harness.sentParams().count == 1)
            #expect(center.reports.first?.status?.state == .received)
        }
    }

    @Test func whileATrackSheetIsOpenTheStatusIsPolledAndStopsWhenItCloses() async throws {
        try await ReportHarness.run { harness in
            harness.refreshInterval = .milliseconds(20)
            let center = try await sentReport(harness)
            let key = try #require(center.reports.first?.key)
            harness.gateway.set(status: .found(state: "fixing"))
            center.showTrack(key)
            #expect(await ReportHarness.eventually { center.reports.first?.status?.state == .fixing })
            center.sheet = nil
            try await Task.sleep(for: .milliseconds(60))
            let settled = harness.gateway.calls("diag.problem.status").count
            try await Task.sleep(for: .milliseconds(120))
            #expect(harness.gateway.calls("diag.problem.status").count == settled)
        }
    }

    @Test func noPollingHappensWithoutATrackSheet() async throws {
        try await ReportHarness.run { harness in
            harness.refreshInterval = .milliseconds(20)
            let center = try await sentReport(harness)
            center.sheet = nil
            try await Task.sleep(for: .milliseconds(60))
            let before = harness.gateway.calls("diag.problem.status").count
            try await Task.sleep(for: .milliseconds(150))
            #expect(harness.gateway.calls("diag.problem.status").count == before)
        }
    }
}
