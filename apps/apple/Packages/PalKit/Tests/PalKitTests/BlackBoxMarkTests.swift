import Foundation
import PalBlackBox
import Synchronization
import Testing

final class BlackBoxClockFake: Sendable {
    private let nanos = Mutex<UInt64>(1_000_000_000)
    private let step = Mutex<UInt64>(0)

    var clock: BlackBox.Clock { { self.tick() } }

    func advance(_ ms: Int) { nanos.withLock { $0 += UInt64(ms) * 1_000_000 } }
    func costPerRead(micros: Int) { step.withLock { $0 = UInt64(micros) * 1_000 } }
    private func tick() -> UInt64 {
        let extra = step.withLock { $0 }
        return nanos.withLock { value in
            value += extra
            return value
        }
    }
}

struct BlackBoxScenario {
    let clock = BlackBoxClockFake()
    let box: BlackBox

    init(limits: BlackBoxLimits = .standard) {
        let fake = clock
        box = BlackBox(limits: limits, clock: fake.clock)
    }

    func at(_ ms: Int) { clock.advance(ms) }

    func marks(endingAfter ms: Int) -> [BlackBoxMark.Kind] {
        clock.advance(ms)
        return box.snapshot().marks.map(\.kind)
    }
}

struct BlackBoxMarkTests {
    private let question = "Which of the two made-up folders should the made-up tool open?"

    @Test func aSettledQuestionCardThatDisappearsWithNothingInItsPlaceIsMarked() {
        let run = BlackBoxScenario()
        run.box.page(.open, rows: 1)
        run.box.row(.drawn, key: "row:card", kind: .clarify)
        run.at(5_000)
        run.box.server(name: "clarify.settled", key: "p1")
        run.box.row(.removed, key: "row:card", kind: .clarify)
        run.at(8_000)
        run.box.page(.refresh, rows: 2)
        run.box.row(.drawn, key: "row:answered", kind: .clarifyAnswered)
        #expect(run.marks(endingAfter: 3_000) == [.rowVanished])
    }

    @Test func aSettledQuestionCardThatBecomesTheAnsweredCardInTheSameRowHasNoMark() {
        let run = BlackBoxScenario()
        run.box.row(.drawn, key: "row:card", kind: .clarify)
        run.at(1_000)
        run.box.server(name: "clarify.settled", key: "p1")
        run.box.row(.changed, key: "row:card", kind: .clarifyAnswered)
        #expect(run.marks(endingAfter: 5_000).isEmpty)
    }

    @Test func textThatArrivesInUnderAFifthOfASecondButIsDrawnFourSecondsLaterIsMarkedLate() {
        let run = BlackBoxScenario()
        run.at(100)
        run.box.server(name: "message.interim", key: "m1", text: question)
        run.at(4_400)
        run.box.row(.drawn, key: "row:m1", kind: .assistant, text: question)
        let marks = run.box.snapshot().marks
        #expect(marks.map(\.kind) == [.textDrawnLate])
        #expect(marks.first?.detailMs == 4_400)
    }

    @Test func textThatArrivesAndIsNeverDrawnIsMarked() {
        let run = BlackBoxScenario()
        run.box.server(name: "message.complete", key: "m1", text: question)
        #expect(run.marks(endingAfter: 6_000) == [.textNeverDrawn])
    }

    @Test func textDrawnPromptlyHasNoMark() {
        let run = BlackBoxScenario()
        run.box.server(name: "message.complete", key: "m1", text: question)
        run.at(60)
        run.box.row(.drawn, key: "row:m1", kind: .assistant, text: question)
        #expect(run.marks(endingAfter: 6_000).isEmpty)
    }

    @Test func aSilentReplyThatIsNeverDrawnHasNoMark() {
        let run = BlackBoxScenario()
        run.box.server(name: "message.complete", key: "m1", text: "[SILENT]")
        #expect(run.marks(endingAfter: 6_000).isEmpty)
    }

    @Test func aSentMessageWhoseStoredTextChangesIsMarked() {
        let run = BlackBoxScenario()
        let typed = "please read @notes/made-up.txt and summarise it"
        run.box.send(key: "sub-1", text: typed)
        run.box.row(.drawn, key: "submission:sub-1", kind: .user, submission: "sub-1", text: typed)
        run.at(3_000)
        run.box.page(.refresh, rows: 2)
        run.box.row(.changed, key: "submission:sub-1", kind: .user, submission: "sub-1", text: typed + String(repeating: "x", count: 900))
        #expect(run.marks(endingAfter: 3_000) == [.sentTextChanged])
    }

    @Test func aSentMessageThatKeepsItsTextHasNoMark() {
        let run = BlackBoxScenario()
        let typed = "hello there"
        run.box.send(key: "sub-1", text: typed)
        run.box.row(.drawn, key: "submission:sub-1", kind: .user, submission: "sub-1", text: typed)
        run.at(2_000)
        run.box.row(.removed, key: "submission:sub-1", kind: .user, submission: "sub-1")
        run.box.row(.drawn, key: "row:7", kind: .user, submission: "sub-1", text: typed)
        #expect(run.marks(endingAfter: 3_000).isEmpty)
    }

    @Test func aTapOnAnInputThatGetsNoFocusWithinASecondIsMarked() {
        let run = BlackBoxScenario()
        run.box.tap(input: "composer")
        #expect(run.marks(endingAfter: 1_500) == [.inputTapNoFocus])
    }

    @Test func aTapThatOpensTheKeyboardHasNoMark() {
        let run = BlackBoxScenario()
        run.box.tap(input: "composer")
        run.at(120)
        run.box.focus(input: "composer")
        #expect(run.marks(endingAfter: 3_000).isEmpty)
    }

    @Test func aTapOnAnInputThatAlreadyHasFocusHasNoMark() {
        let run = BlackBoxScenario()
        run.box.focus(input: "composer")
        run.at(500)
        run.box.tap(input: "composer")
        #expect(run.marks(endingAfter: 3_000).isEmpty)
    }

    @Test func aTapTooCloseToTheEndToJudgeHasNoMark() {
        let run = BlackBoxScenario()
        run.box.tap(input: "composer")
        #expect(run.marks(endingAfter: 400).isEmpty)
    }

    @Test func aNormalChatWithAReconnectHasNoMark() {
        let run = BlackBoxScenario()
        let typed = "made-up question"
        let reply = "made-up answer with a few more words"
        run.box.connection(.live)
        run.box.page(.open, rows: 0)
        run.box.tap(input: "composer")
        run.at(80)
        run.box.focus(input: "composer")
        run.at(900)
        run.box.send(key: "sub-1", text: typed)
        run.box.row(.drawn, key: "submission:sub-1", kind: .user, submission: "sub-1", text: typed)
        run.at(400)
        run.box.server(name: "message.start", key: "t1")
        run.box.server(name: "message.complete", key: "m1", text: reply)
        run.at(40)
        run.box.row(.drawn, key: "row:m1", kind: .assistant, text: reply)
        run.at(5_000)
        run.box.connection(.attaching)
        run.box.row(.removed, key: "submission:sub-1", kind: .user, submission: "sub-1")
        run.box.row(.removed, key: "row:m1", kind: .assistant)
        run.at(1_200)
        run.box.page(.reconnect, rows: 2)
        run.box.connection(.live)
        run.box.row(.drawn, key: "row:1", kind: .user, submission: "sub-1", text: typed)
        run.box.row(.drawn, key: "row:m1", kind: .assistant, text: reply)
        #expect(run.marks(endingAfter: 6_000).isEmpty)
    }

    @Test func aReconnectWhoseRowsReturnWithoutAnyPageNoteStillHasNoMarkWhileOffline() {
        let run = BlackBoxScenario()
        run.box.row(.drawn, key: "row:a", kind: .assistant, text: "made-up")
        run.at(300)
        run.box.connection(.detached)
        run.box.row(.removed, key: "row:a", kind: .assistant)
        run.at(10_000)
        run.box.connection(.live)
        run.box.row(.drawn, key: "row:a", kind: .assistant, text: "made-up")
        #expect(run.marks(endingAfter: 6_000).isEmpty)
    }
}
