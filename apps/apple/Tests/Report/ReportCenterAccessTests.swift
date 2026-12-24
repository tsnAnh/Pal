import Foundation
import PalProtocol
import PalReport
import Testing

@testable import Pal

@MainActor
@Suite("Report center access")
struct ReportCenterAccessTests {
    @Test func theOwnerSeesTheReportEntryPoints() async throws {
        try await ReportHarness.run { harness in
            harness.capture = ReportTestImage.capture(maskRects: [], hasTranscript: true, onChatRoute: false)
            let center = await harness.ownerCenter()
            #expect(center.availability == .available)
            #expect(center.isAvailable)
            center.beginReport()
            #expect(center.activeForm != nil)
        }
    }

    @Test(arguments: [ReportTestGateway.Status.notOwner, .unsupported])
    func aRefusedProbeHidesTheEntryPointsAndTheyDoNothing(refusal: ReportTestGateway.Status) async throws {
        try await ReportHarness.run { harness in
            harness.gateway.set(status: refusal)
            harness.capture = ReportTestImage.capture(maskRects: [], hasTranscript: true, onChatRoute: false)
            let center = await harness.ownerCenter()
            #expect(!center.isAvailable)
            center.beginReport()
            await center.screenshotTaken()
            center.offerCrash()
            await center.sendCrashReport()
            #expect(center.sheet == nil)
            #expect(center.banner == nil)
            #expect(harness.sentParams().isEmpty)
            #expect(center.reports.isEmpty)
        }
    }

    @Test func aCachedAvailableVerdictSurvivesAnOfflineOrUnknownProbe() async throws {
        try await ReportHarness.run { harness in
            _ = await harness.ownerCenter()
            harness.gateway.set(status: .offline)
            let next = harness.makeCenter()
            #expect(next.isAvailable)
            await next.refresh()
            #expect(next.availability == .available)
            #expect(next.isAvailable)
        }
    }

    @Test func notOwnerAfterAnAvailableVerdictHidesAndClearsTheCache() async throws {
        try await ReportHarness.run { harness in
            _ = await harness.ownerCenter()
            harness.gateway.set(status: .notOwner)
            let center = harness.makeCenter()
            await center.refresh()
            #expect(!center.isAvailable)
            harness.gateway.set(status: .offline)
            let after = harness.makeCenter()
            await after.refresh()
            #expect(!after.isAvailable)
        }
    }

    @Test func anUnknownProbeWithNothingCachedStaysHidden() async throws {
        try await ReportHarness.run { harness in
            harness.gateway.set(status: .offline)
            let center = await harness.ownerCenter()
            #expect(center.availability == .unknown)
            #expect(!center.isAvailable)
        }
    }

    @Test func theProbeNeverRunsWhileTheConnectionIsNotLive() async throws {
        try await ReportHarness.run { harness in
            harness.live = false
            let center = await harness.ownerCenter()
            #expect(harness.gateway.calls("diag.problem.status").isEmpty)
            #expect(!center.isAvailable)
        }
    }

    @Test func signedOutThereIsNoOutboxAndNoEntryPoint() async throws {
        try await ReportHarness.run { harness in
            harness.account = nil
            let center = await harness.ownerCenter()
            center.beginReport()
            #expect(!center.isAvailable)
            #expect(center.sheet == nil)
            #expect(!FileManager.default.fileExists(atPath: harness.directory.path))
        }
    }

    @Test func reportsLiveInAHashedAccountFolderThatNamesNeitherAddressNorUser() async throws {
        try await ReportHarness.run { harness in
            harness.capture = ReportTestImage.capture(maskRects: [], hasTranscript: true, onChatRoute: false)
            let center = await harness.ownerCenter()
            center.beginReport()
            let form = try #require(center.activeForm)
            await form.send()
            let stored = harness.storedText
            #expect(!stored.isEmpty)
            #expect(!stored.contains("pal.example.test"))
            #expect(!stored.contains("owner-name"))
            let folders = try FileManager.default.contentsOfDirectory(atPath: harness.directory.path)
            #expect(folders.count == 1)
            #expect(folders.allSatisfy { $0.count >= 32 && $0.allSatisfy { $0.isHexDigit } })
        }
    }

    @Test func aDifferentAccountGetsItsOwnOutboxAndNeverSeesTheOtherReports() async throws {
        try await ReportHarness.run { harness in
            harness.capture = ReportTestImage.capture(maskRects: [], hasTranscript: true, onChatRoute: false)
            let center = await harness.ownerCenter()
            center.beginReport()
            await center.activeForm?.send()
            #expect(center.reports.count == 1)
            harness.account = "https://other.example.test|someone"
            await center.refresh()
            #expect(center.reports.isEmpty)
            #expect(center.sheet == nil)
            harness.account = "https://pal.example.test|owner-name"
            await center.refresh()
            #expect(center.reports.count == 1)
        }
    }

    @Test func signingOutClearsTheVisibleStateAndOpenSheets() async throws {
        try await ReportHarness.run { harness in
            harness.capture = ReportTestImage.capture(maskRects: [], hasTranscript: true, onChatRoute: false)
            let center = await harness.ownerCenter()
            center.beginReport()
            #expect(center.sheet != nil)
            harness.account = nil
            await center.refresh()
            #expect(center.sheet == nil)
            #expect(center.reports.isEmpty)
            #expect(!center.isAvailable)
        }
    }
}
