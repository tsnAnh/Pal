import Foundation
import PalChat
import SwiftUI
import Testing

@testable import Pal

@MainActor
@Suite("Chat scroll size anchor")
struct ChatScrollAnchorTests {
    private static let farFromNewest = ChatScrollGeometry(
        offsetY: 100, contentHeight: 5_000, containerHeight: 700, containerWidth: 900, insetTop: 0, insetBottom: 0
    )

    private func readerAtRest() -> ChatScrollController {
        let scroll = ChatScrollController()
        scroll.observe(.interacting)
        scroll.send(.geometry(Self.farFromNewest))
        scroll.observe(.idle)
        return scroll
    }

    private func waitForTop(_ scroll: ChatScrollController) async {
        let deadline = ContinuousClock.now + .seconds(3)
        while scroll.sizeAnchor != .top, ContinuousClock.now < deadline { try? await Task.sleep(for: .milliseconds(20)) }
    }

    @Test("a list at the newest edge keeps growing at the bottom")
    func newestEdgeAnchorsBottom() {
        #expect(ChatScrollController().sizeAnchor == .bottom)
    }

    @Test("a reader at rest anchors the top so content below never moves the rows")
    func readerAtRestAnchorsTop() {
        let scroll = readerAtRest()
        #expect(!scroll.isPinnedToBottom)
        #expect(scroll.sizeAnchor == .top)
    }

    @Test("a scroll in motion anchors the bottom so rows realized above never move the rows")
    func movingScrollAnchorsBottom() {
        let scroll = readerAtRest()
        scroll.observe(.interacting)
        #expect(scroll.sizeAnchor == .bottom)
        scroll.observe(.idle)
        #expect(scroll.sizeAnchor == .top)
    }

    @Test("rows added above the reader anchor the bottom until the page settles, then the top again")
    func holdAboveReaderSettles() async {
        let scroll = readerAtRest()
        scroll.holdAboveReader()
        #expect(scroll.sizeAnchor == .bottom)
        await waitForTop(scroll)
        #expect(scroll.sizeAnchor == .top)
    }

    @Test("a tail window move, whose rows land at once, stops anchoring the bottom well before an older page would")
    func tailMoveHoldIsShort() async {
        let scroll = readerAtRest()
        scroll.tailMoved()
        #expect(scroll.sizeAnchor == .bottom)
        try? await Task.sleep(for: ChatScrollController.aboveHoldInterval * 0.7)
        #expect(scroll.sizeAnchor == .top)
    }

    @Test("an older page still loading keeps the bottom anchor past the settle interval")
    func holdAboveReaderWaitsForTheLoad() async {
        let scroll = readerAtRest()
        scroll.olderLoadingChanged(true)
        try? await Task.sleep(for: ChatScrollController.aboveHoldInterval * 2)
        #expect(scroll.sizeAnchor == .bottom)
        scroll.olderLoadingChanged(false)
        await waitForTop(scroll)
        #expect(scroll.sizeAnchor == .top)
    }
}
