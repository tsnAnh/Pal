import Foundation
import Testing

@testable import PalReport

struct ReportProgressTests {
    private let receivedAt = Date(timeIntervalSince1970: 1_800_000_100)
    private let seenAt = Date(timeIntervalSince1970: 1_800_000_900)

    private func stored(
        state: ReportState?, joined: Int = 0, workaround: String? = nil, build: String = "261222.0833",
        delivery: ReportDelivery = .sent(number: 7), expired: Bool = false
    ) -> StoredReport {
        var report = StoredReport(
            key: "key-0000000000000000", createdAt: Date(timeIntervalSince1970: 1_800_000_000), accountID: "account-one",
            sentence: "", device: "Test Phone", appVersion: "1.4", build: build, problem: nil, includesChat: false, hasScreenshot: false
        )
        report.delivery = delivery
        report.expired = expired
        if let state {
            report.status = ReportStatus(state: state, joined: joined, workaround: workaround, receivedAt: receivedAt)
            report.firstSeen[state.rawValue] = seenAt
        }
        return report
    }

    private typealias Steps = [ReportProgress.Status]

    @Test(arguments: [
        (ReportState.received, "261222.0833", false, [ReportProgress.Status.done, .pending, .pending, .pending], false),
        (.reproduced, "261222.0833", false, [.done, .done, .pending, .pending], false),
        (.fixing, "261222.0833", false, [.done, .done, .current, .pending], false),
        (.fixing, "261223.0100", true, [.done, .done, .current, .pending], false),
        (.newBuild, "261222.0833", false, [.done, .done, .done, .current], false),
        (.newBuild, "261222.0700", false, [.done, .done, .done, .current], false),
        (.newBuild, "261221.2359", false, [.done, .done, .done, .current], false),
        (.newBuild, "261223.0100", false, [.done, .done, .done, .done], true),
        (.newBuild, "261222.0900", false, [.done, .done, .done, .done], true),
        (.newBuild, "261222.0833", true, [.done, .done, .done, .done], true),
        (.newBuild, "junk", false, [.done, .done, .done, .current], false),
    ])
    private func stepsFollowTheServerStateAndTheBuildOnTheDevice(
        state: ReportState, running: String, staged: Bool, expected: [ReportProgress.Status], fixed: Bool
    ) {
        let progress = ReportProgress.derive(from: stored(state: state), runningBuild: running, updateStaged: staged)
        #expect(progress.steps.map(\.status) == expected)
        #expect(progress.fixedOnDevice == fixed)
        #expect(progress.steps.map(\.step) == [.received, .reproduced, .fixing, .newBuildOnDevice])
    }

    @Test func aReportThatWasNotSentHasNothingDone() {
        for delivery in [ReportDelivery.waiting, .sending, .failed(reason: "invalid_params")] {
            let progress = ReportProgress.derive(from: stored(state: nil, delivery: delivery), runningBuild: "261230.0000", updateStaged: true)
            #expect(progress.steps.allSatisfy { $0.status == .pending })
            #expect(!progress.fixedOnDevice)
        }
    }

    @Test func aSentReportWithNoStatusYetCountsAsReceived() {
        let progress = ReportProgress.derive(from: stored(state: nil), runningBuild: "261222.0833", updateStaged: false)
        #expect(progress.steps.map(\.status) == [.done, .pending, .pending, .pending])
    }

    @Test func datesComeFromTheServerForReceivedAndFromFirstSightingForTheRest() {
        let progress = ReportProgress.derive(from: stored(state: .fixing), runningBuild: "261222.0833", updateStaged: false)
        #expect(progress.steps[0].at == receivedAt)
        #expect(progress.steps[2].at == seenAt)
        #expect(progress.steps[3].at == nil)
    }

    @Test func mergedReportsAreNotedOnTheReproducedStep() {
        let merged = ReportProgress.derive(from: stored(state: .reproduced, joined: 3), runningBuild: "1", updateStaged: false)
        #expect(merged.steps[1].note == "Merged with 3 earlier reports")
        let one = ReportProgress.derive(from: stored(state: .reproduced, joined: 1), runningBuild: "1", updateStaged: false)
        #expect(one.steps[1].note == "Merged with 1 earlier report")
        let none = ReportProgress.derive(from: stored(state: .reproduced, joined: 0), runningBuild: "1", updateStaged: false)
        #expect(none.steps[1].note == nil)
    }

    @Test func theWorkaroundAndExpiryPassThrough() {
        let progress = ReportProgress.derive(from: stored(state: .fixing, workaround: "Pull to refresh"), runningBuild: "1", updateStaged: false)
        #expect(progress.workaround == "Pull to refresh")
        #expect(!progress.expired)
        let gone = ReportProgress.derive(from: stored(state: .fixing, expired: true), runningBuild: "1", updateStaged: false)
        #expect(gone.expired)
    }

    @Test func buildNumbersCompareAsDottedIntegers() {
        #expect(ReportBuildNumber("261222.0833")! < ReportBuildNumber("261222.0900")!)
        #expect(ReportBuildNumber("1.10")! > ReportBuildNumber("1.9")!)
        #expect(ReportBuildNumber("1.0")! == ReportBuildNumber("1")!)
        #expect(ReportBuildNumber("2")! > ReportBuildNumber("1.99.99")!)
    }

    @Test(arguments: ["", "abc", "1..2", "1.x", ".5", "1.2.", " ", "1 2", "-1"])
    private func junkBuildNumbersParseToNothing(text: String) {
        #expect(ReportBuildNumber(text) == nil)
        #expect(!ReportBuildNumber.isNewer(text, than: "1"))
        #expect(!ReportBuildNumber.isNewer("2", than: text))
    }

    @Test func aHugeComponentDoesNotCrash() {
        #expect(ReportBuildNumber("99999999999999999999999.1") == nil)
    }
}
