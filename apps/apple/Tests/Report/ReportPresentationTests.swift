import Foundation
import PalReport
import Testing

@testable import Pal

@MainActor
@Suite("Report presentation")
struct ReportPresentationTests {
    private func opened(_ harness: ReportHarness) async throws -> (ReportCenter, ReportFormModel) {
        harness.capture = ReportTestImage.capture(maskRects: [], hasTranscript: true, onChatRoute: false)
        let center = await harness.ownerCenter()
        center.beginReport()
        return (center, try #require(center.activeForm))
    }

    @Test func aSentReportSwitchesTheSheetToItsTrackScreen() async throws {
        try await ReportHarness.run { harness in
            let (center, form) = try await opened(harness)
            form.sentence = "the list went blank"
            await form.send()
            #expect(form.phase == .sent(1))
            let key = try #require(center.reports.first?.key)
            #expect(center.sheet == .track(key))
            #expect(form.reportKey == key)
        }
    }

    @Test func aRetriedReportSwitchesTheSheetToItsTrackScreen() async throws {
        try await ReportHarness.run { harness in
            let (center, form) = try await opened(harness)
            harness.gateway.set(send: .refuse("invalid_params"))
            form.sentence = "the list went blank"
            await form.send()
            guard case .failed = form.phase else {
                Issue.record("expected the send to fail")
                return
            }
            #expect(center.activeForm === form)
            harness.gateway.set(send: .accept(4))
            await form.retry()
            #expect(form.phase == .sent(4))
            #expect(center.sheet == .track(try #require(center.reports.first?.key)))
        }
    }

    @Test func aFormCancelledWhileSendingStaysClosedWhenTheReportLands() async throws {
        try await ReportHarness.run { harness in
            let (center, form) = try await opened(harness)
            form.sentence = "the list went blank"
            let sending = Task { await form.send() }
            form.cancel()
            await sending.value
            #expect(center.sheet == nil)
        }
    }

    @Test func openingTheFixedReportShowsItsTrackAndDismissesTheBanner() async throws {
        try await ReportHarness.run { harness in
            let (center, form) = try await opened(harness)
            form.sentence = "the list went blank"
            await form.send()
            harness.gateway.set(status: .found(state: "new_build"))
            harness.build = "101"
            await center.refresh()
            let fixed = try #require(center.fixedReport)
            center.openFixed()
            #expect(center.sheet == .track(fixed.key))
            #expect(center.fixedReport == nil)
        }
    }

    @Test func restartingForAFixedReportOnlyActsOnAStagedUpdate() async throws {
        try await ReportHarness.run { harness in
            let center = await harness.ownerCenter()
            var restarts = 0
            center.restartToUpdate = { restarts += 1 }
            center.restartForFixed()
            #expect(restarts == 0)
            center.updateStaged = { true }
            center.restartForFixed()
            #expect(restarts == 1)
        }
    }

    @Test func theDeviceLineNamesTheDeviceTheVersionAndTheBuild() async throws {
        try await ReportHarness.run { harness in
            let center = await harness.ownerCenter()
            #expect(center.deviceLine == "Test Phone 99, TestOS 1, Pal 1.4 (100.1)")
        }
    }

    @Test(arguments: [
        ("too_many_unsent", "Too many reports are waiting to send. Wait for some to go through first."),
        ("storage", "Pal could not save the report on this device."),
        ("build", "Pal could not prepare the report."),
        ("signed_out", "You are signed out. Sign in to send the report."),
        ("invalid_params", "Your server did not accept the report. The report is still on this device."),
        ("anything_else", "Your server did not accept the report. The report is still on this device."),
    ])
    func aFailureReadsInPlainWords(reason: String, expected: String) {
        #expect(ReportCopy.failure(reason).sentence == expected)
    }

    @Test func aServerRefusalLeadsWithTheServerClauseSoItCanBeColoured() {
        let failure = ReportCopy.failure("invalid_params")
        #expect(failure.lead == "Your server did not accept the report.")
        #expect(failure.rest == " The report is still on this device.")
        #expect(ReportCopy.failure("storage").rest.isEmpty)
    }

    @Test func trackLinesShowTimesNotesAndTheStartOfTheFix() {
        let zone = TimeZone(secondsFromGMT: 0) ?? .gmt
        let locale = Locale(identifier: "en_GB")
        let received = ReportProgress.Line(step: .received, status: .done, at: Date(timeIntervalSince1970: 1_800_000_120), note: nil)
        let reproduced = ReportProgress.Line(
            step: .reproduced, status: .done, at: Date(timeIntervalSince1970: 1_800_000_540), note: "Merged with 1 earlier report"
        )
        let fixing = ReportProgress.Line(step: .fixing, status: .current, at: Date(timeIntervalSince1970: 1_800_000_600), note: nil)
        let pending = ReportProgress.Line(step: .newBuildOnDevice, status: .pending, at: nil, note: nil)
        #expect(ReportCopy.detail(received, zone: zone, locale: locale) == "08:02")
        #expect(ReportCopy.detail(reproduced, zone: zone, locale: locale) == "08:09, merged with 1 earlier report")
        #expect(ReportCopy.detail(fixing, zone: zone, locale: locale) == "Started 08:10")
        #expect(ReportCopy.detail(pending, zone: zone, locale: locale) == nil)
    }

    @Test func eachStepHasAPlainTitle() {
        let titles = ReportProgress.Step.allCases.map(ReportCopy.title)
        #expect(titles == ["Received", "Reproduced", "Fixing", "New build on this device"])
    }
}
