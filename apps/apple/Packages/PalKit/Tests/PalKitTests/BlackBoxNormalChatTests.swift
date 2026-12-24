import Foundation
import PalBlackBox
import Testing

struct BlackBoxNormalChatTests {
    private let reply = "Here is a made-up answer about the made-up folder you asked for."
    private let ask = "Please look at the made-up folder"
    private let card = "Which of the two made-up folders should the made-up tool open?"

    private func ending(_ run: BlackBoxScenario, after ms: Int = 8_000) -> [String] {
        run.at(ms)
        return run.box.snapshot().marks.map { "\($0.kind.rawValue)@\($0.at)" }
    }

    private func askAndAnswer(_ run: BlackBoxScenario) {
        run.box.send(key: "s1", text: ask)
        run.box.row(.drawn, key: "submission:s1", kind: .user, submission: "s1", text: ask)
        run.at(200)
        run.box.server(name: "input.absorbed", key: "seq:1", text: ask)
    }

    @Test func chat01PlainChatWithNoReconnect() {
        let run = BlackBoxScenario()
        run.box.page(.open, rows: 0)
        askAndAnswer(run)
        run.at(300)
        run.box.server(name: "message.interim", key: "seq:2", text: reply)
        run.at(80)
        run.box.row(.drawn, key: "row:a1", kind: .assistant)
        run.at(900)
        run.box.server(name: "message.complete", key: "seq:3", text: reply)
        run.at(60)
        run.box.row(.changed, key: "row:a1", kind: .assistant, text: reply)
        #expect(ending(run) == [])
    }

    @Test func chat02ReconnectBeforeTheReply() {
        let run = BlackBoxScenario()
        run.box.page(.open, rows: 0)
        askAndAnswer(run)
        run.at(500)
        run.box.connection(.attaching)
        run.at(2_500)
        run.box.page(.reconnect, rows: 1)
        run.box.connection(.live)
        run.at(40)
        run.box.row(.removed, key: "submission:s1", kind: .user, submission: "s1")
        run.box.row(.drawn, key: "row:u1", kind: .user, text: ask)
        run.at(1_000)
        run.box.server(name: "message.complete", key: "seq:3", text: reply)
        run.at(50)
        run.box.row(.drawn, key: "row:a1", kind: .assistant, text: reply)
        #expect(ending(run) == [])
    }

    @Test func chat03ReconnectMidStreamAndTheRowsApplyTwoSecondsAfterThePage() {
        let run = BlackBoxScenario()
        run.box.page(.open, rows: 0)
        askAndAnswer(run)
        run.at(300)
        run.box.server(name: "message.interim", key: "seq:2", text: reply)
        run.at(60)
        run.box.row(.drawn, key: "live:a1", kind: .assistant)
        run.at(400)
        run.box.connection(.attaching)
        run.at(1_800)
        run.box.page(.reconnect, rows: 2)
        run.box.connection(.live)
        run.at(2_000)
        run.box.row(.removed, key: "live:a1", kind: .assistant)
        run.box.row(.drawn, key: "row:a1", kind: .assistant, text: reply)
        #expect(ending(run) == [])
    }

    @Test func chat04ReconnectAfterTheReplyWithTheLiveRowReKeyedToTheStoredRow() {
        let run = BlackBoxScenario()
        run.box.page(.open, rows: 0)
        askAndAnswer(run)
        run.at(300)
        run.box.server(name: "message.complete", key: "seq:2", text: reply)
        run.at(60)
        run.box.row(.drawn, key: "live:a1", kind: .assistant, text: reply)
        run.at(10_000)
        run.box.connection(.attaching)
        run.at(1_200)
        run.box.page(.reconnect, rows: 2)
        run.box.connection(.live)
        run.at(1_700)
        run.box.row(.removed, key: "live:a1", kind: .assistant)
        run.box.row(.drawn, key: "row:a1", kind: .assistant, text: reply)
        #expect(ending(run) == [])
    }

    @Test func chat05ReplyArrivesJustBeforeAResyncAndTheStoredPageDrawsItThreeSecondsLater() {
        let run = BlackBoxScenario()
        run.box.page(.open, rows: 0)
        askAndAnswer(run)
        run.at(300)
        run.box.server(name: "message.complete", key: "seq:9", text: reply)
        run.box.connection(.resyncing)
        run.at(3_200)
        run.box.page(.resync, rows: 2)
        run.box.connection(.live)
        run.at(100)
        run.box.row(.drawn, key: "row:a1", kind: .assistant, text: reply)
        #expect(ending(run) == [])
    }

    @Test func chat06ResyncWhileAQuestionCardIsOpen() {
        let run = BlackBoxScenario()
        run.box.page(.open, rows: 0)
        run.box.server(name: "clarify.request", key: "seq:4")
        run.box.row(.drawn, key: "live:card", kind: .clarify)
        run.at(6_000)
        run.box.connection(.resyncing)
        run.at(1_000)
        run.box.page(.resync, rows: 3)
        run.box.connection(.live)
        run.at(1_600)
        run.box.row(.removed, key: "live:card", kind: .clarify)
        run.box.row(.drawn, key: "row:card", kind: .clarify)
        #expect(ending(run) == [])
    }

    @Test func chat07TheQuestionCardSettlesAfterTheReconnect() {
        let run = BlackBoxScenario()
        run.box.row(.drawn, key: "live:card", kind: .clarify)
        run.at(3_000)
        run.box.connection(.attaching)
        run.at(1_500)
        run.box.page(.reconnect, rows: 3)
        run.box.connection(.live)
        run.at(900)
        run.box.row(.removed, key: "live:card", kind: .clarify)
        run.box.row(.drawn, key: "row:card", kind: .clarify)
        run.at(4_000)
        run.box.server(name: "clarify.settled", key: "seq:6")
        run.at(40)
        run.box.row(.changed, key: "row:card", kind: .clarifyAnswered)
        #expect(ending(run) == [])
    }

    @Test func chat08RowsAppliedFiveSecondsAfterTheReloadPage() {
        let run = BlackBoxScenario()
        run.box.row(.drawn, key: "live:card", kind: .clarify)
        run.box.row(.drawn, key: "live:a1", kind: .assistant, text: reply)
        run.at(4_000)
        run.box.connection(.attaching)
        run.at(900)
        run.box.page(.reconnect, rows: 4)
        run.box.connection(.live)
        run.at(5_000)
        run.box.row(.removed, key: "live:card", kind: .clarify)
        run.box.row(.removed, key: "live:a1", kind: .assistant)
        run.box.row(.drawn, key: "row:a1", kind: .assistant, text: reply)
        run.box.row(.drawn, key: "row:card", kind: .clarify)
        #expect(ending(run) == [])
    }

    @Test func chat09TheReplyReachesTheScreenFromTheStoredPageTrimmed() {
        let run = BlackBoxScenario()
        run.box.page(.open, rows: 0)
        askAndAnswer(run)
        run.at(300)
        run.box.server(name: "message.complete", key: "seq:2", text: "\n\(reply)\n\n")
        run.box.connection(.resyncing)
        run.at(900)
        run.box.page(.resync, rows: 2)
        run.box.connection(.live)
        run.at(100)
        run.box.row(.drawn, key: "row:a1", kind: .assistant, text: reply)
        run.at(500)
        run.box.server(name: "message.complete", key: "seq:2", text: "\n\(reply)\n\n")
        #expect(ending(run) == [])
    }

    @Test func chat10ConnectionIsLiveAgainBeforeThePageIsRecordedAndTheCompletionReplays() {
        let run = BlackBoxScenario()
        run.box.page(.open, rows: 0)
        askAndAnswer(run)
        run.at(300)
        run.box.server(name: "message.complete", key: "seq:2", text: reply)
        run.at(60)
        run.box.row(.drawn, key: "live:a1", kind: .assistant, text: reply)
        run.at(5_000)
        run.box.connection(.attaching)
        run.at(300)
        run.box.connection(.live)
        run.at(100)
        run.box.row(.removed, key: "live:a1", kind: .assistant)
        run.at(2_400)
        run.box.page(.reconnect, rows: 2)
        run.at(30)
        run.box.row(.drawn, key: "row:a1", kind: .assistant, text: reply)
        run.at(200)
        run.box.server(name: "message.complete", key: "seq:2", text: reply)
        #expect(ending(run) == [])
    }
}

struct BlackBoxRealBugsStayMarkedTests {
    private let card = "Which of the two made-up folders should the made-up tool open?"

    @Test func aQuestionCardRemovedWhileLiveWithNoReloadIsStillMarked() {
        let run = BlackBoxScenario()
        run.box.page(.open, rows: 1)
        run.box.row(.drawn, key: "row:card", kind: .clarify)
        run.at(9_000)
        run.box.row(.removed, key: "row:card", kind: .clarify)
        #expect(run.marks(endingAfter: 6_000) == [.rowVanished])
    }

    @Test func aQuestionCardRemovedLongAfterAReloadIsStillMarked() {
        let run = BlackBoxScenario()
        run.box.row(.drawn, key: "row:card", kind: .clarify)
        run.box.connection(.attaching)
        run.at(800)
        run.box.page(.reconnect, rows: 1)
        run.box.connection(.live)
        run.at(30_000)
        run.box.row(.removed, key: "row:card", kind: .clarify)
        #expect(run.marks(endingAfter: 6_000) == [.rowVanished])
    }

    @Test func streamedTextThatNeverReachesARowIsStillMarked() {
        let run = BlackBoxScenario()
        run.box.server(name: "message.interim", key: "seq:2", text: card)
        #expect(run.marks(endingAfter: 6_000) == [.textNeverDrawn])
    }

    @Test func textThatNeverReachesARowAfterAReloadIsStillMarked() {
        let run = BlackBoxScenario()
        run.box.server(name: "message.complete", key: "seq:2", text: card)
        run.box.connection(.resyncing)
        run.at(900)
        run.box.page(.resync, rows: 1)
        run.box.connection(.live)
        #expect(run.marks(endingAfter: 20_000) == [.textNeverDrawn])
    }

    @Test func textDrawnFarAfterTheReloadIsStillMarkedLate() {
        let run = BlackBoxScenario()
        run.box.server(name: "message.complete", key: "seq:2", text: card)
        run.box.connection(.resyncing)
        run.at(900)
        run.box.page(.resync, rows: 1)
        run.box.connection(.live)
        run.at(12_000)
        run.box.row(.drawn, key: "row:a1", kind: .assistant, text: card)
        #expect(run.marks(endingAfter: 1_000) == [.textDrawnLate])
    }

    @Test func aTapOnTheComposerWithNoFocusIsStillMarked() {
        let run = BlackBoxScenario()
        run.box.connection(.attaching)
        run.box.page(.reconnect, rows: 1)
        run.box.connection(.live)
        run.box.tap(input: "composer")
        #expect(run.marks(endingAfter: 3_000) == [.inputTapNoFocus])
    }

    @Test func aSentTextThatComesBackChangedIsStillMarked() {
        let run = BlackBoxScenario()
        run.box.send(key: "s1", text: "please open the made-up folder")
        run.box.row(.drawn, key: "submission:s1", kind: .user, submission: "s1", text: "please open the made-up folder")
        run.at(500)
        run.box.row(.changed, key: "submission:s1", kind: .user, submission: "s1", text: "please open the made-up folder now")
        #expect(run.marks(endingAfter: 3_000) == [.sentTextChanged])
    }

    @Test func aSentTextThatOnlyLosesTrailingWhitespaceIsNotMarked() {
        let run = BlackBoxScenario()
        run.box.send(key: "s1", text: "please open the made-up folder\n")
        run.box.row(.drawn, key: "submission:s1", kind: .user, submission: "s1", text: "please open the made-up folder")
        #expect(run.marks(endingAfter: 3_000) == [])
    }
}
