import Foundation
import PalChat
import Testing

@Suite("Chat scroll machine tail window")
struct ChatScrollMachineTailTests {
    private func readingMachine() -> ChatScrollMachine {
        var machine = ChatScrollMachine()
        let bottom = ChatScrollGeometry(offsetY: 500, contentHeight: 1000, containerHeight: 500, containerWidth: 400, insetTop: 0, insetBottom: 0)
        let reading = ChatScrollGeometry(
            offsetY: 300, contentHeight: 1000, containerHeight: 500, containerWidth: 400, insetTop: 0, insetBottom: 0,
            topAnchor: ChatRowAnchor(rowID: "b", offsetInRow: 20)
        )
        _ = machine.handle(.rowsChanged(["a", "b", "c"]))
        _ = machine.handle(.geometry(bottom))
        _ = machine.handle(.geometry(reading))
        return machine
    }

    @Test func tailWindowMoveWhileReadingEmitsNothingAndBecomesTheBaseline() {
        var machine = readingMachine()
        #expect(machine.handle(.tailMoved(["x", "a", "b", "c"])) == .none)
        #expect(machine.unseen == 0)
        #expect(machine.handle(.rowsChanged(["x", "a", "b", "c", "d"])) == .none)
        #expect(machine.unseen == 1)
        #expect(machine.handle(.rowsChanged(["y", "x", "a", "b", "c", "d"])) == .restore(ChatRowAnchor(rowID: "b", offsetInRow: 20)))
    }

    @Test func rowsPrependedWhileTheReaderIsFlingingNeverWriteTheScrollPosition() {
        var machine = readingMachine()
        let moving = ChatScrollGeometry(
            offsetY: 280, contentHeight: 1000, containerHeight: 500, containerWidth: 400, insetTop: 0, insetBottom: 0,
            topAnchor: ChatRowAnchor(rowID: "b", offsetInRow: 40)
        )
        _ = machine.handle(.userScrollBegan)
        #expect(machine.handle(.geometry(moving)) == .none)
        #expect(machine.handle(.rowsChanged(["x", "a", "b", "c"])) == .none)
        #expect(machine.handle(.geometry(moving)) == .none)
        _ = machine.handle(.userScrollEnded)
        #expect(machine.handle(.rowsChanged(["y", "x", "a", "b", "c"])) == .restore(ChatRowAnchor(rowID: "b", offsetInRow: 40)))
    }

    @Test func followsTheNewestRowOnlyWhilePinnedOrChasingTheBottom() {
        var machine = ChatScrollMachine()
        #expect(machine.followsBottom)
        _ = machine.handle(.jumpToNewest(animated: false))
        #expect(machine.followsBottom)
        _ = machine.handle(.revealRow("a"))
        #expect(!machine.followsBottom)
        #expect(!readingMachine().followsBottom)
    }
}
