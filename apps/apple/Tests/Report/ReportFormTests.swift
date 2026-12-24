import Foundation
import PalBlackBox
import PalProtocol
import PalReport
import Testing

@testable import Pal

@MainActor
@Suite("Report form")
struct ReportFormTests {
    private func opened(_ harness: ReportHarness, capture: ReportScreenCapture? = nil) async throws -> (ReportCenter, ReportFormModel) {
        harness.capture = capture ?? ReportTestImage.capture(maskRects: [ReportTestImage.upperRegion], hasTranscript: true, onChatRoute: true)
        let center = await harness.ownerCenter()
        center.beginReport()
        return (center, try #require(center.activeForm))
    }

    @Test func theFormStartsWithTheScreenshotOnAndTheChatOff() async throws {
        try await ReportHarness.run { harness in
            let (_, form) = try await opened(harness)
            #expect(form.includeScreenshot)
            #expect(!form.includeChat)
            #expect(form.sentence.isEmpty)
            #expect(form.phase == .editing)
        }
    }

    @Test func theChatToggleDoesNotCarryOverToTheNextReport() async throws {
        try await ReportHarness.run { harness in
            let (center, first) = try await opened(harness)
            first.includeChat = true
            first.cancel()
            center.beginReport()
            #expect(try #require(center.activeForm).includeChat == false)
        }
    }

    @Test func beginningAReportCapturesTheScreenBeforeTheSheetShows() async throws {
        try await ReportHarness.run { harness in
            harness.capture = ReportTestImage.capture(maskRects: [], hasTranscript: true, onChatRoute: false)
            let center = await harness.ownerCenter()
            harness.capture = nil
            center.beginReport()
            let form = try #require(center.activeForm)
            #expect(!form.hasCapture)
            harness.capture = ReportTestImage.capture(maskRects: [], hasTranscript: true, onChatRoute: false)
            center.sheet = nil
            center.beginReport()
            #expect(try #require(center.activeForm).hasCapture)
        }
    }

    @Test func withChatOffNeitherTheTokenNorTheChatLineLeavesTheDeviceOrTouchesTheDisk() async throws {
        try await ReportHarness.run { harness in
            let (_, form) = try await opened(harness)
            form.sentence = "the list went blank"
            await form.send()
            #expect(form.phase == .sent(1))
            let params = try #require(harness.sentParams().last)
            let wire = ReportHarness.json(params)
            #expect(!wire.contains(ReportPlant.token))
            #expect(!wire.contains(ReportPlant.chatLine))
            #expect(params["black_box"]?["chat"] == nil)
            #expect(params["include_chat"]?.boolValue == false)
            #expect(!harness.storedText.contains(ReportPlant.token))
            #expect(!harness.storedText.contains(ReportPlant.chatLine))

            let encoded = try #require(params["screenshot"]?.stringValue)
            let picture = try #require(Data(base64Encoded: encoded))
            let read = try ReportTestImage.recognized(picture)
            #expect(!read.contains(ReportTestImage.normalized(ReportPlant.chatLine)))
            #expect(!read.contains(ReportTestImage.normalized(ReportPlant.token)))
            #expect(read.contains(ReportTestImage.normalized(ReportPlant.marker)))
        }
    }

    @Test func withChatOnTheChatLineAppearsOnlyInsideTheChatField() async throws {
        try await ReportHarness.run { harness in
            let (_, form) = try await opened(harness)
            form.includeChat = true
            await form.send()
            var params = try #require(harness.sentParams().last)
            #expect(params["include_chat"]?.boolValue == true)
            let chat = try #require(params["black_box"]?["chat"]?.stringValue)
            #expect(chat.contains(ReportPlant.chatLine))
            guard case .object(var object) = params, case .object(var blackBox)? = object["black_box"] else {
                Issue.record("unexpected params shape")
                return
            }
            blackBox["chat"] = nil
            object["black_box"] = .object(blackBox)
            object["screenshot"] = nil
            params = .object(object)
            #expect(!ReportHarness.json(params).contains(ReportPlant.chatLine))
        }
    }

    @Test func withChatOnTheScreenshotIsNotCovered() async throws {
        try await ReportHarness.run { harness in
            let (_, form) = try await opened(harness)
            form.includeChat = true
            await form.settleScreenshot()
            let picture = try #require(form.screenshot)
            let read = try ReportTestImage.recognized(picture)
            #expect(read.contains(ReportTestImage.normalized(ReportPlant.chatLine)))
        }
    }

    @Test func turningTheChatBackOffCoversTheScreenshotAgain() async throws {
        try await ReportHarness.run { harness in
            let (_, form) = try await opened(harness)
            form.includeChat = true
            await form.settleScreenshot()
            form.includeChat = false
            await form.settleScreenshot()
            let read = try ReportTestImage.recognized(try #require(form.screenshot))
            #expect(!read.contains(ReportTestImage.normalized(ReportPlant.chatLine)))
        }
    }

    @Test func aChatScreenWithNoTranscriptRegionIsCoveredEntirely() async throws {
        try await ReportHarness.run { harness in
            let capture = ReportTestImage.capture(maskRects: [], hasTranscript: false, onChatRoute: true)
            let (_, form) = try await opened(harness, capture: capture)
            await form.settleScreenshot()
            let read = try ReportTestImage.recognized(try #require(form.screenshot))
            #expect(!read.contains(ReportTestImage.normalized(ReportPlant.chatLine)))
            #expect(!read.contains(ReportTestImage.normalized(ReportPlant.token)))
            #expect(!read.contains(ReportTestImage.normalized(ReportPlant.marker)))
        }
    }

    @Test func aNonChatScreenWithNoRegionsIsLeftAlone() async throws {
        try await ReportHarness.run { harness in
            let capture = ReportTestImage.capture(maskRects: [], hasTranscript: false, onChatRoute: false)
            let (_, form) = try await opened(harness, capture: capture)
            await form.settleScreenshot()
            let read = try ReportTestImage.recognized(try #require(form.screenshot))
            #expect(read.contains(ReportTestImage.normalized(ReportPlant.marker)))
        }
    }

    @Test func ifMaskingFailsTheReportGoesWithoutAnyScreenshot() async throws {
        try await ReportHarness.run { harness in
            let capture = ReportTestImage.capture(maskRects: [ReportTestImage.upperRegion], hasTranscript: true, onChatRoute: true, scale: 0)
            let (center, form) = try await opened(harness, capture: capture)
            await form.send()
            #expect(form.phase == .sent(1))
            #expect(harness.sentParams().last?["screenshot"] == nil)
            #expect(center.reports.first?.hasScreenshot == false)
            #expect(!harness.storedText.contains("screenshot.bin"))
        }
    }

    @Test func turningTheScreenshotOffSendsNoPicture() async throws {
        try await ReportHarness.run { harness in
            let (_, form) = try await opened(harness)
            form.includeScreenshot = false
            await form.send()
            #expect(harness.sentParams().last?["screenshot"] == nil)
        }
    }

    @Test func aSendWithoutAConnectionIsQueuedOnTheDeviceAndSendsItselfWhenTheConnectionReturns() async throws {
        try await ReportHarness.run { harness in
            let (center, form) = try await opened(harness)
            harness.live = false
            harness.gateway.set(send: .offline)
            form.sentence = "offline problem"
            await form.send()
            #expect(form.phase == .queuedOffline)
            #expect(harness.sentParams().isEmpty)
            let queued = try #require(center.reports.first)
            #expect(queued.delivery == .waiting)
            #expect(harness.storedText.contains("payload.json"))

            harness.live = true
            harness.gateway.set(send: .accept(42))
            await center.refresh()
            await center.refresh()
            let sent = harness.sentParams()
            #expect(sent.count == 1)
            #expect(sent.last?["key"]?.stringValue == queued.key)
            #expect(center.reports.first?.delivery == .sent(number: 42))
        }
    }

    @Test func aRefusedReportFailsStaysOnDiskAndSendsAgainOnRetry() async throws {
        try await ReportHarness.run { harness in
            let (center, form) = try await opened(harness)
            harness.gateway.set(send: .refuse("invalid_params"))
            await form.send()
            #expect(form.phase == .failed("invalid_params"))
            #expect(center.reports.first?.delivery == .failed(reason: "invalid_params"))
            #expect(harness.storedText.contains("payload.json"))

            harness.gateway.set(send: .accept(9))
            await form.retry()
            #expect(form.phase == .sent(9))
            #expect(center.reports.first?.delivery == .sent(number: 9))
            let keys = Set(harness.sentParams().compactMap { $0["key"]?.stringValue })
            #expect(keys.count == 1)
        }
    }

    @Test func tappingSendTwiceStoresOneReport() async throws {
        try await ReportHarness.run { harness in
            let (center, form) = try await opened(harness)
            async let first: Void = form.send()
            async let second: Void = form.send()
            _ = await (first, second)
            #expect(center.reports.count == 1)
            #expect(harness.sentParams().count == 1)
        }
    }

    @Test func aVeryLongSentenceIsKeptWholeUpToTheLimit() async throws {
        try await ReportHarness.run { harness in
            let (_, form) = try await opened(harness)
            form.sentence = String(repeating: "a", count: 2_000)
            #expect(form.sentence.count == 2_000)
            form.sentence = String(repeating: "a", count: 2_500)
            #expect(form.sentence.count == ReportLimits.sentenceScalars)
            await form.send()
            #expect(harness.sentParams().last?["sentence"]?.stringValue?.count == 2_000)
        }
    }

    @Test func sendingDropsTheRawCaptureAndClosingDropsTheMaskedThumbnail() async throws {
        try await ReportHarness.run { harness in
            let (_, form) = try await opened(harness)
            await form.settleScreenshot()
            harness.live = false
            await form.send()
            #expect(!form.hasCapture)
            #expect(form.startedWithCapture)
            #expect(form.screenshot != nil)
            form.cancel()
            #expect(form.screenshot == nil)
        }
    }

    @Test func cancellingDropsTheCaptureAndClosesTheSheet() async throws {
        try await ReportHarness.run { harness in
            let (center, form) = try await opened(harness)
            form.cancel()
            #expect(!form.hasCapture)
            #expect(center.sheet == nil)
            #expect(center.reports.isEmpty)
        }
    }

    @Test func theDeviceAndVersionRideAlongWithTheReport() async throws {
        try await ReportHarness.run { harness in
            let (_, form) = try await opened(harness)
            await form.send()
            let params = try #require(harness.sentParams().last)
            #expect(params["device"]?.stringValue == "Test Phone 99, TestOS 1")
            #expect(params["app_version"]?.stringValue == "1.4 (100.1)")
        }
    }

    @Test func thePreviewComesFromAFreshBlackBoxSnapshot() async throws {
        try await ReportHarness.run { harness in
            let (_, form) = try await opened(harness)
            await form.loadPreview()
            let preview = try #require(form.preview)
            #expect(preview.summary.label.hasPrefix("Last "))
            #expect(!preview.rows.isEmpty)
            #expect(!ReportHarness.json(.string(preview.rows.map(\.text).joined())).contains(ReportPlant.chatLine))
        }
    }

    @Test func aProblemKeyRidesAlongWhenTheReportStartsFromAnError() async throws {
        try await ReportHarness.run { harness in
            harness.capture = ReportTestImage.capture(maskRects: [], hasTranscript: true, onChatRoute: false)
            let center = await harness.ownerCenter()
            let key = try #require(ReportProblemKey(source: "gateway", method: "chat.send", reason: "timeout", code: nil))
            center.beginReport(problem: key)
            await center.activeForm?.send()
            #expect(harness.sentParams().last?["problem"]?["method"]?.stringValue == "chat.send")
        }
    }
}
