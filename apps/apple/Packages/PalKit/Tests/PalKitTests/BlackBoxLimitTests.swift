import Foundation
import PalBlackBox
import PalDiagnostics
import Testing

struct BlackBoxLimitTests {
    @Test func eventsOlderThanTwoMinutesAreDropped() {
        let run = BlackBoxScenario()
        run.box.tap(input: "old")
        run.at(119_000)
        run.box.tap(input: "kept")
        run.at(2_000)
        run.box.tap(input: "new")
        let inputs = run.box.snapshot().entries.compactMap { entry -> String? in
            if case .tap(let input) = entry.event { input } else { nil }
        }
        #expect(inputs == ["kept", "new"])
        #expect(run.box.snapshot().stats.evicted == 0)
    }

    @Test func theEventCountLimitDropsTheOldestFirst() {
        var limits = BlackBoxLimits()
        limits.maxEvents = 50
        let run = BlackBoxScenario(limits: limits)
        for index in 0..<200 { run.box.tap(input: "i\(index)") }
        let snapshot = run.box.snapshot()
        #expect(snapshot.entries.count == 50)
        #expect(snapshot.stats.evicted == 150)
        #expect(snapshot.entries.first.map { "\($0.event)" }?.contains("i150") == true)
    }

    @Test func theEncodedSizeLimitHoldsAgainstTheRealFile() throws {
        let run = BlackBoxScenario()
        for index in 0..<4_000 {
            run.box.row(.drawn, key: "row:\(index)", kind: .assistant, submission: "submission-\(index)", text: String(repeating: "a", count: 30))
            run.at(1)
        }
        let snapshot = run.box.snapshot()
        let bytes = try snapshot.encoded().count
        #expect(snapshot.entries.count < 4_000)
        #expect(bytes <= snapshot.limits.maxEncodedBytes + 2_048, "file is \(bytes) bytes")
        #expect(run.box.footprint.encodedBytes <= snapshot.limits.maxEncodedBytes)
    }

    @Test func theMemoryLimitCountsRealTextHeldOnlyInMemory() {
        var limits = BlackBoxLimits()
        limits.maxMemoryBytes = 40_000
        let run = BlackBoxScenario(limits: limits)
        let big = String(repeating: "m", count: 3_000)
        for _ in 0..<100 { run.box.send(key: "s", text: big) }
        let footprint = run.box.footprint
        #expect(footprint.memoryBytes <= 40_000)
        #expect(footprint.events < 100)
        #expect(footprint.events >= 1)
    }

    @Test func textLongerThanTheMemoryCapIsKeptAsALengthOnly() {
        let run = BlackBoxScenario()
        run.box.send(key: "s", text: String(repeating: "m", count: run.box.limits.maxPlainCharacters + 1))
        guard case .send(_, let text)? = run.box.snapshot().entries.first?.event else {
            Issue.record("no send event")
            return
        }
        #expect(text.length == run.box.limits.maxPlainCharacters + 1)
        #expect(text.plain == nil)
    }

    @Test func aRecordThatOverrunsItsTimeBudgetShedsHalfTheBufferAndThreeInARowPauseRecording() {
        let run = BlackBoxScenario()
        for index in 0..<40 { run.box.tap(input: "i\(index)") }
        run.clock.costPerRead(micros: 5_000)
        run.box.tap(input: "slow-1")
        #expect(run.box.footprint.events <= 21)
        run.box.tap(input: "slow-2")
        run.box.tap(input: "slow-3")
        let paused = run.box.snapshot().stats
        #expect(paused.overruns == 3)
        #expect(paused.pauses == 1)
        run.clock.costPerRead(micros: 0)
        run.box.tap(input: "during-pause")
        #expect(run.box.snapshot().stats.skipped == 1)
        run.at(10_001)
        run.box.tap(input: "after-pause")
        let inputs = run.box.snapshot().entries.compactMap { entry -> String? in
            if case .tap(let input) = entry.event { input } else { nil }
        }
        #expect(inputs.last == "after-pause")
        #expect(!inputs.contains("during-pause"))
    }

    @Test func aFastRecordClearsTheOverrunStreak() {
        let run = BlackBoxScenario()
        run.clock.costPerRead(micros: 5_000)
        run.box.tap(input: "slow")
        run.box.tap(input: "slow")
        run.clock.costPerRead(micros: 0)
        run.box.tap(input: "fast")
        run.clock.costPerRead(micros: 5_000)
        run.box.tap(input: "slow")
        run.box.tap(input: "slow")
        #expect(run.box.snapshot().stats.pauses == 0)
    }

    @Test func manyThreadsRecordingNeverExceedTheLimitsOrCrash() async {
        let box = BlackBox()
        await withTaskGroup(of: Void.self) { group in
            for worker in 0..<8 {
                group.addTask {
                    for index in 0..<3_000 { box.row(.changed, key: "w\(worker)-\(index)", kind: .assistant, text: "made-up \(index)") }
                }
            }
        }
        let footprint = box.footprint
        #expect(footprint.events <= box.limits.maxEvents)
        #expect(footprint.encodedBytes <= box.limits.maxEncodedBytes)
        #expect(footprint.memoryBytes <= box.limits.maxMemoryBytes)
    }

    @Test func eachRecordCostsFarLessThanItsBudgetWithRealTextInMemory() {
        let box = BlackBox()
        let text = String(repeating: "made-up words ", count: 100)
        let clock = ContinuousClock()
        let samples = (0..<2_000).map { index in
            clock.measure { box.row(.changed, key: "row:\(index % 50)", kind: .assistant, text: text) }
        }.map { $0.components.attoseconds / 1_000_000_000_000 }.sorted()
        let budgetMicros = Int64(box.limits.eventBudgetMicros)
        #expect(samples[samples.count / 2] < budgetMicros / 4, "median \(samples[samples.count / 2]) us")
        #expect(box.snapshot().stats.pauses == 0)
    }

    @Test func aFailingStoreNeverThrowsAndLogsNoRecordingContent() async {
        let log = DiagnosticRecorder()
        let store = BlackBoxStore(fileURL: URL(fileURLWithPath: "/dev/null/blackbox.json"), diagnostics: log.diagnostics)
        let box = BlackBox(store: store, diagnostics: log.diagnostics)
        box.send(key: "s", text: "made-up chat line 4417")
        await box.flush()
        #expect(log.events.contains { $0.category == "blackbox" })
        #expect(!log.transcript.contains("4417"))
    }

    @Test func aFileFromAFutureVersionIsRefused() throws {
        let future = Data(#"{"version":99}"#.utf8)
        #expect(throws: BlackBoxSnapshot.DecodeError.unsupportedVersion(99)) { try BlackBoxSnapshot.decode(future) }
    }
}
