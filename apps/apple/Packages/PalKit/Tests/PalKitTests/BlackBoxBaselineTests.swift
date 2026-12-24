import Foundation
import PalBlackBox
import Testing

struct BlackBoxBaselineTests {
    private func tightScenario(events: Int = 4) -> BlackBoxScenario {
        var limits = BlackBoxLimits()
        limits.maxEvents = events
        return BlackBoxScenario(limits: limits)
    }

    private func fill(_ run: BlackBoxScenario, count: Int, spacingMs: Int = 100) {
        for index in 0..<count {
            run.box.server(name: "tool.start", key: "k\(index)")
            run.at(spacingMs)
        }
    }

    private func replayed(_ run: BlackBoxScenario) throws -> (live: [BlackBoxMark.Kind], replay: [BlackBoxMark.Kind]) {
        let snapshot = run.box.snapshot()
        let decoded = try BlackBoxSnapshot.decode(snapshot.encoded())
        return (snapshot.marks.map(\.kind), decoded.replayedMarks().map(\.kind))
    }

    @Test func aTapOnAnInputThatWasFocusedBeforeTheOldestKeptEventIsNotMarked() throws {
        let run = tightScenario()
        run.box.focus(input: "composer")
        run.at(100)
        fill(run, count: 5)
        run.box.tap(input: "composer")
        run.at(3_000)
        let result = try replayed(run)
        #expect(result.live == [])
        #expect(result.replay == [])
    }

    @Test func focusSurvivesTheEventsAgeingOutOfTheWindow() throws {
        let run = BlackBoxScenario()
        run.box.focus(input: "composer")
        run.at(130_000)
        run.box.tap(input: "composer")
        run.at(3_000)
        let result = try replayed(run)
        #expect(result.live == [])
        #expect(result.replay == [])
    }

    @Test func aRemovalWhileDetachedStaysUnmarkedAfterTheDetachEventIsEvicted() throws {
        let run = tightScenario()
        run.box.connection(.detached)
        run.at(100)
        fill(run, count: 5)
        run.at(3_000)
        run.box.row(.removed, key: "row:1", kind: .assistant)
        run.at(3_000)
        let result = try replayed(run)
        #expect(result.live == [])
        #expect(result.replay == [])
    }

    @Test func aTextAlreadyOnScreenBeforeTheOldestKeptEventCountsAsDrawn() throws {
        let run = tightScenario()
        run.box.row(.drawn, key: "row:1", kind: .assistant, text: "made-up reply")
        run.at(100)
        fill(run, count: 5)
        run.box.server(name: "message.complete", key: "seq:9", text: "made-up reply")
        run.at(5_000)
        let result = try replayed(run)
        #expect(result.live == [])
        #expect(result.replay == [])
    }

    @Test func aRemovalWhoseReplacementWasEvictedIsTooCloseToTheStartToJudge() throws {
        let run = tightScenario(events: 3)
        run.box.row(.drawn, key: "row:2", kind: .user, submission: "s1")
        run.at(100)
        fill(run, count: 2)
        run.box.row(.removed, key: "row:1", kind: .user, submission: "s1")
        run.at(3_000)
        let result = try replayed(run)
        #expect(result.live == [])
        #expect(result.replay == [])
    }

    @Test func aRealVanishInsideTheKeptWindowIsStillMarked() throws {
        let run = tightScenario()
        run.box.row(.drawn, key: "row:1", kind: .clarify)
        run.at(100)
        fill(run, count: 5)
        run.at(3_000)
        run.box.row(.removed, key: "row:1", kind: .clarify)
        run.at(3_000)
        let result = try replayed(run)
        #expect(result.live == [.rowVanished])
        #expect(result.replay == [.rowVanished])
    }

    @Test func theKeptStateIsBoundedAndStaysInsideTheMemoryLimit() {
        var limits = BlackBoxLimits()
        limits.maxEvents = 10
        let run = BlackBoxScenario(limits: limits)
        let text = String(repeating: "x", count: 3_000)
        for index in 0..<300 {
            run.box.row(.drawn, key: "row:\(index)", kind: .assistant, text: text)
            run.box.send(key: "sub-\(index)", text: text)
            run.at(10)
        }
        let snapshot = run.box.snapshot()
        #expect(snapshot.baseline.rows.count == BlackBoxBaseline.maxRows)
        #expect(snapshot.baseline.sends.count == BlackBoxBaseline.maxSends)
        #expect(run.box.footprint.memoryBytes <= limits.maxMemoryBytes)
        #expect(run.box.footprint.encodedBytes <= limits.maxEncodedBytes)
    }

    @Test func aRecordingWrittenBeforeTheBaselineExistedStillDecodes() throws {
        let run = BlackBoxScenario()
        run.box.tap(input: "composer")
        run.at(3_000)
        var object = try #require(JSONSerialization.jsonObject(with: run.box.snapshot().encoded()) as? [String: Any])
        object["baseline"] = nil
        let legacy = try JSONSerialization.data(withJSONObject: object)
        let decoded = try BlackBoxSnapshot.decode(legacy)
        #expect(decoded.baseline == BlackBoxBaseline())
        #expect(decoded.replayedMarks().map(\.kind) == [.inputTapNoFocus])
    }

    @Test func aSendEvictedBeforeItsRowChangedStillMarksTheChange() throws {
        let run = tightScenario()
        run.box.send(key: "s1", text: "made-up note")
        run.at(100)
        fill(run, count: 5)
        run.box.row(.changed, key: "row:1", kind: .user, submission: "s1", text: "made-up other note!")
        run.at(3_000)
        let result = try replayed(run)
        #expect(result.live == [.sentTextChanged])
        #expect(result.replay == [.sentTextChanged])
    }
}
