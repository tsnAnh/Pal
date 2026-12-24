import Foundation
import PalReport
import Testing

@testable import Pal

@MainActor
@Suite("Report redelivery")
struct ReportRedeliveryTests {
    @Test func aSendThatTimedOutWhileTheConnectionLooksLiveIsRetriedWithoutAnyConnectionChange() async throws {
        try await ReportHarness.run { harness in
            harness.retryInterval = .milliseconds(50)
            harness.capture = ReportTestImage.capture(maskRects: [], hasTranscript: false, onChatRoute: false)
            let center = await harness.ownerCenter()
            center.beginReport()
            let form = try #require(center.activeForm)
            harness.gateway.set(send: .offline)
            form.sentence = "slow problem"
            await form.send()
            #expect(form.phase == .queuedOffline)
            #expect(center.reports.first?.delivery == .waiting)

            harness.gateway.set(send: .accept(43))
            let delivered = await ReportHarness.eventually { center.reports.first?.delivery == .sent(number: 43) }
            #expect(delivered)
            #expect(harness.sentParams().count == 2)
        }
    }
}
