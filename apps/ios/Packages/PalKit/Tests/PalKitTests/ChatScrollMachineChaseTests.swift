import Foundation
import PalChat
import Testing

private func geo(
    offset: Double, content: Double = 44_410, container: Double = 321.6, insetBottom: Double = 143.7, anchor: ChatRowAnchor? = nil
) -> ChatScrollGeometry {
    ChatScrollGeometry(
        offsetY: offset, contentHeight: content, containerHeight: container, containerWidth: 900,
        insetTop: 55, insetBottom: insetBottom, topAnchor: anchor
    )
}

private let restOffset = 44_410 - 321.6 - 55
private let pastTheEnd = geo(offset: restOffset + 143.7)
private let short = geo(offset: 43_621)
private let rest = geo(offset: restOffset)

private func chasingMachine(from offset: Double = 42_581.5, animated: Bool = false) -> ChatScrollMachine {
    var machine = ChatScrollMachine()
    _ = machine.handle(.geometry(rest))
    _ = machine.handle(.userScrollBegan)
    _ = machine.handle(.geometry(geo(offset: offset)))
    _ = machine.handle(.userScrollEnded)
    _ = machine.handle(.jumpToNewest(animated: animated))
    return machine
}

@Suite("Chat scroll machine chase")
struct ChatScrollMachineChaseTests {
    @Test func aJumpThatLandsPastTheEndAndBouncesBackKeepsFollowing() {
        var machine = chasingMachine()
        #expect(machine.handle(.geometry(pastTheEnd)) == .clampToContent)
        #expect(machine.followsBottom)
        #expect(machine.handle(.geometry(short)) == .scrollToBottom(animated: false))
        #expect(machine.state == .pinnedToBottom)
        #expect(!machine.showsJumpButton)
        #expect(machine.handle(.geometry(rest)) == .none)
    }

    @Test func anInstantJumpThatLandsShortIsRepairedWithoutASizeChange() {
        var machine = chasingMachine()
        #expect(machine.handle(.geometry(geo(offset: restOffset - 2.5))) == .scrollToBottom(animated: false))
        #expect(machine.handle(.geometry(rest)) == .none)
        #expect(machine.state == .pinnedToBottom)
    }

    @Test func aJumpTooFarToGlideIsInstantAndRepaired() {
        var machine = chasingMachine(animated: true)
        #expect(machine.handle(.geometry(geo(offset: restOffset - 2.5))) == .scrollToBottom(animated: false))
    }

    @Test func aGlideIsNeverCutShortByItsOwnOffsets() {
        var machine = chasingMachine(from: restOffset - 600, animated: true)
        for offset in stride(from: restOffset - 590, to: restOffset - 2, by: 100) {
            #expect(machine.handle(.geometry(geo(offset: offset))) == .none)
        }
        #expect(machine.handle(.geometry(rest)) == .none)
        #expect(machine.state == .pinnedToBottom)
    }

    @Test func aRepairThatLandsShortSeveralTimesKeepsFollowing() {
        var machine = chasingMachine()
        _ = machine.handle(.geometry(geo(offset: 43_170, content: 43_576)))
        _ = machine.handle(.geometry(rest))
        #expect(machine.handle(.geometry(geo(offset: 42_829, content: 43_576))) == .scrollToBottom(animated: false))
        for offset in [42_830.0, 42_910, 42_830, 42_950] {
            #expect(machine.handle(.geometry(geo(offset: offset, content: 43_576))) == .scrollToBottom(animated: false))
            #expect(machine.state == .pinnedToBottom)
        }
    }

    @Test func aRepeatedReportWhileTheRepairIsStillLandingKeepsFollowing() {
        var machine = chasingMachine()
        _ = machine.handle(.geometry(pastTheEnd))
        _ = machine.handle(.geometry(short))
        #expect(machine.handle(.geometry(short)) == .none)
        #expect(machine.handle(.geometry(geo(offset: 43_634))) == .scrollToBottom(animated: false))
        #expect(machine.state == .pinnedToBottom)
    }

    @Test func aSecondJumpWhileTheListIsPastTheEndKeepsTheChase() {
        var machine = chasingMachine()
        _ = machine.handle(.geometry(pastTheEnd))
        _ = machine.handle(.jumpToNewest(animated: false))
        _ = machine.handle(.geometry(short))
        #expect(machine.followsBottom)
    }

    @Test func onceAtRestAnOffsetMoveWithoutAGestureIsTheReaderAgain() {
        var machine = chasingMachine()
        _ = machine.handle(.geometry(pastTheEnd))
        _ = machine.handle(.geometry(rest))
        #expect(machine.handle(.geometry(short)) == .none)
        #expect(machine.state == .readingHistory)
    }

    @Test func aGestureDuringTheChaseIsTheReader() {
        var machine = chasingMachine()
        _ = machine.handle(.geometry(pastTheEnd))
        _ = machine.handle(.userScrollBegan)
        #expect(machine.handle(.geometry(short)) == .none)
        _ = machine.handle(.userScrollEnded)
        #expect(machine.handle(.geometry(geo(offset: 43_500))) == .none)
        #expect(machine.state == .readingHistory)
    }

    @Test func aReaderCarriedPastTheEndAndBackIsNeverTakenToTheNewestRow() {
        var machine = ChatScrollMachine()
        _ = machine.handle(.geometry(rest))
        _ = machine.handle(.geometry(short))
        #expect(machine.state == .readingHistory)
        _ = machine.handle(.geometry(pastTheEnd))
        #expect(machine.handle(.geometry(short)) == .none)
        #expect(machine.state == .readingHistory)
    }
}
