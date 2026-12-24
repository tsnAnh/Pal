import Foundation
import PalBlackBox
import PalProtocol
import PalReport
import Testing

@testable import Pal

@MainActor
@Suite("Report chat scope")
struct ReportChatScopeTests {
    private func opened(_ harness: ReportHarness) async throws -> (ReportCenter, ReportFormModel) {
        harness.capture = ReportTestImage.capture(maskRects: [], hasTranscript: true, onChatRoute: true)
        let center = await harness.ownerCenter()
        center.beginReport()
        return (center, try #require(center.activeForm))
    }

    private func twoChatSnapshot() -> BlackBoxSnapshot {
        let time = ReportTestClock()
        let recorder = BlackBox(clock: time.clock)
        recorder.scoped(to: "bot-a").row(.drawn, key: "row-a", kind: .assistant, text: "answer FAKE-CHAT-LINE-ALPHA")
        time.advance(500)
        recorder.scoped(to: "bot-b").row(.drawn, key: "row-b", kind: .assistant, text: "answer FAKE-CHAT-LINE-BETA")
        time.advance(500)
        return recorder.snapshot()
    }

    @Test func aReportCarriesOnlyTheChatTheScreenWasOnWhenTheReportBegan() async throws {
        try await ReportHarness.run { harness in
            harness.snapshot = twoChatSnapshot()
            harness.chatScope = "bot-b"
            let (_, form) = try await opened(harness)
            harness.chatScope = "bot-a"
            form.includeChat = true
            await form.send()
            let params = try #require(harness.sentParams().last)
            let chat = try #require(params["black_box"]?["chat"]?.stringValue)
            #expect(chat.contains("FAKE-CHAT-LINE-BETA"))
            #expect(!chat.contains("FAKE-CHAT-LINE-ALPHA"))
        }
    }

    @Test func aReportBegunOutsideAnyChatSendsAnEmptyChat() async throws {
        try await ReportHarness.run { harness in
            harness.snapshot = twoChatSnapshot()
            harness.chatScope = nil
            let (_, form) = try await opened(harness)
            harness.chatScope = "bot-a"
            form.includeChat = true
            await form.send()
            let params = try #require(harness.sentParams().last)
            #expect(params["include_chat"]?.boolValue == true)
            #expect(params["black_box"]?["chat"]?.stringValue == "")
            #expect(!ReportHarness.json(params).contains("FAKE-CHAT-LINE"))
        }
    }

    @Test func aReportOpenedFromTheScreenshotPillKeepsTheChatOfTheMomentTheScreenshotWasTaken() async throws {
        try await ReportHarness.run { harness in
            harness.snapshot = twoChatSnapshot()
            harness.capture = ReportTestImage.capture(maskRects: [], hasTranscript: true, onChatRoute: true)
            harness.chatScope = "bot-b"
            let center = await harness.ownerCenter()
            await center.screenshotTaken()
            harness.chatScope = "bot-a"
            center.openPillReport()
            let form = try #require(center.activeForm)
            form.includeChat = true
            await form.send()
            let chat = try #require(harness.sentParams().last?["black_box"]?["chat"]?.stringValue)
            #expect(chat.contains("FAKE-CHAT-LINE-BETA"))
            #expect(!chat.contains("FAKE-CHAT-LINE-ALPHA"))
        }
    }
}
