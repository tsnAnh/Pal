import Testing

@testable import Pal

extension Tag {
    @Tag static var chatListHarness: Self
}

@MainActor
@Suite("ChatListHarnessTests", .tags(.chatListHarness), .serialized)
struct ChatListHarnessTests {
    private func expectPass(_ result: HarnessResultLine) {
        #expect(result.pass, Comment(rawValue: "\(result.scenario): \(result.failures.joined(separator: "; "))"))
    }

    @Test func openLongChat() async throws { expectPass(try await HarnessScenarios.openLongChat()) }

    @Test func streamFollowing() async throws { expectPass(try await HarnessScenarios.streamFollowing()) }

    @Test func streamWhileReading() async throws { expectPass(try await HarnessScenarios.streamWhileReading()) }

    @Test func receiveWhileReading() async throws { expectPass(try await HarnessScenarios.receiveWhileReading()) }

    @Test func sendAtBottom() async throws { expectPass(try await HarnessScenarios.sendAtBottom()) }

    @Test func keyboardAtBottom() async throws { expectPass(try await HarnessScenarios.keyboardAtBottom()) }

    @Test func keyboardWhileReading() async throws { expectPass(try await HarnessScenarios.keyboardWhileReading()) }

    @Test func pageOlder() async throws { expectPass(try await HarnessScenarios.pageOlder()) }

    @Test func reconnectSnapshot() async throws { expectPass(try await HarnessScenarios.reconnectSnapshot()) }

    @Test func queuedCardsOrder() throws { expectPass(try HarnessScenarios.queuedCardsOrder()) }

    @Test func jumpToBottom() async throws { expectPass(try await HarnessScenarios.jumpToBottom()) }

    @Test func backingPixelToleranceOnlyAppliesToRenderedReference() {
        let oneX = HarnessCriteria(tailAtRest: true, referencePixel: 1)
        let twoX = HarnessCriteria(tailAtRest: true, referencePixel: 0.5)
        let residual = 0.5793495178222656
        #expect(oneX.tailFailure(offsetGap: 0, renderedGap: residual) == nil)
        #expect(twoX.tailFailure(offsetGap: 0, renderedGap: residual) != nil)
        #expect(oneX.tailFailure(offsetGap: residual, renderedGap: 0) != nil)
        #expect(oneX.tailFailure(offsetGap: 0, renderedGap: 1.1) != nil)
    }

    @Test func delayedFramesStillPresentAnIntermediateJumpOffset() {
        let firstFrame = ContinuousClock.now
        var glide = ChatListGlide(from: 100, duration: 0.35)
        #expect(glide.advance(to: firstFrame) == 0)
        let secondFrame = glide.advance(to: firstFrame.advanced(by: .seconds(1)))
        let intermediate = glide.offset(toward: 2_000, progress: secondFrame)
        #expect(intermediate > 100 && intermediate < 2_000)
    }

    @Test func openTallTail() async throws { expectPass(try await HarnessScenarios.openTallTail()) }
}
