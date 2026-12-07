import PalChat
import Testing

@Suite("Stream commit gate")
struct StreamCommitGateTests {
    private let start = ContinuousClock.now

    @Test func theFirstChunkShowsAtOnce() {
        var gate = StreamCommitGate()
        #expect(gate.offer(at: start, final: false) == .commitNow)
    }

    @Test func chunksInsideTheIntervalWaitForTheRestOfIt() {
        var gate = StreamCommitGate()
        _ = gate.offer(at: start, final: false)
        #expect(gate.offer(at: start.advanced(by: .milliseconds(40)), final: false) == .wait(.milliseconds(110)))
        #expect(gate.offer(at: start.advanced(by: .milliseconds(149)), final: false) == .wait(.milliseconds(1)))
        #expect(gate.offer(at: start.advanced(by: .milliseconds(150)), final: false) == .commitNow)
    }

    @Test func theFinalChunkAndTheEndOfTheTurnNeverWait() {
        var gate = StreamCommitGate()
        _ = gate.offer(at: start, final: false)
        #expect(gate.offer(at: start.advanced(by: .milliseconds(5)), final: true) == .commitNow)
        #expect(gate.offer(at: start.advanced(by: .milliseconds(10)), final: false) == .wait(.milliseconds(145)))
    }

    @Test func aDeferredFlushRestartsTheInterval() {
        var gate = StreamCommitGate()
        _ = gate.offer(at: start, final: false)
        gate.committed(at: start.advanced(by: .milliseconds(150)))
        #expect(gate.offer(at: start.advanced(by: .milliseconds(200)), final: false) == .wait(.milliseconds(100)))
    }

    @Test func aResetShowsTheNextChunkAtOnce() {
        var gate = StreamCommitGate()
        _ = gate.offer(at: start, final: false)
        gate.reset()
        #expect(gate.offer(at: start.advanced(by: .milliseconds(1)), final: false) == .commitNow)
    }

    @Test func aZeroIntervalNeverWaits() {
        var gate = StreamCommitGate(interval: .zero)
        _ = gate.offer(at: start, final: false)
        #expect(gate.offer(at: start, final: false) == .commitNow)
    }
}
