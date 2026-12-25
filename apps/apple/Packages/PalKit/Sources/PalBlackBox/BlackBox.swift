import Foundation
import PalDiagnostics
import Synchronization

public final class BlackBox: Sendable {
    public static let shared = BlackBox(store: BlackBoxStore(fileURL: BlackBoxStore.cachesURL(), diagnostics: .osLog()), diagnostics: .osLog())

    static let serverEvents: Set<String> = [
        "message.start", "message.interim", "message.complete", "input.absorbed", "tool.start", "tool.complete",
        "clarify.request", "clarify.settled", "approval.request", "approval.settled", "session.info", "session.replay_gap",
        "error", "connection.request", "connection.update",
    ]
    static let silentReply = "[SILENT]"
    static let identifierLimit = 64

    public typealias Clock = @Sendable () -> UInt64

    private struct State {
        var entries: [BlackBoxEntry] = []
        var encodedBytes = 0
        var plainBytes = 0
        var stats = BlackBoxStats()
        var strikes = 0

        var baseline = BlackBoxBaseline()

        mutating func evict(_ count: Int) {
            guard count > 0 else { return }
            for entry in entries.prefix(count) {
                encodedBytes -= entry.encodedBytes
                plainBytes -= entry.plainBytes
                baseline.fold(entry)
            }
            entries.removeFirst(min(count, entries.count))
        }

        func exceeds(_ limits: BlackBoxLimits) -> Bool {
            let encoded = encodedBytes + baseline.encodedBytes
            return entries.count > limits.maxEvents || encoded > limits.maxEncodedBytes
                || encoded + plainBytes + baseline.plainBytes > limits.maxMemoryBytes
        }

        mutating func trim(nowMs: Int, _ limits: BlackBoxLimits) {
            let cutoff = nowMs - limits.windowMs
            var expired = 0
            while expired < entries.count, entries[expired].t < cutoff { expired += 1 }
            evict(expired)
            var overflow = 0
            while !entries.isEmpty, exceeds(limits) {
                evict(1)
                overflow += 1
            }
            stats.evicted += overflow
        }
    }

    public let limits: BlackBoxLimits
    private let clock: Clock
    private let startNanos: UInt64
    private let platform: String
    private let store: BlackBoxStore?
    private let diagnostics: Diagnostics
    private let state = Mutex(State())
    private let pausedUntilMs = Atomic<Int>(-1)
    private let skipped = Atomic<Int>(0)
    private let enabled = Atomic<Bool>(true)
    private let revision = Atomic<Int>(0)
    private let checkpointer = Mutex<Task<Void, Never>?>(nil)

    public init(
        limits: BlackBoxLimits = .standard,
        store: BlackBoxStore? = nil,
        diagnostics: Diagnostics = .silent,
        clock: @escaping Clock = { DispatchTime.now().uptimeNanoseconds }
    ) {
        self.limits = limits
        self.clock = clock
        self.store = store
        self.diagnostics = diagnostics
        startNanos = clock()
        platform = Self.currentPlatform
    }

    static var currentPlatform: String {
        #if os(macOS)
        "macOS"
        #else
        "iOS"
        #endif
    }

    public var isEnabled: Bool {
        get { enabled.load(ordering: .relaxed) }
        set { enabled.store(newValue, ordering: .relaxed) }
    }

    public func record(_ make: @autoclosure () -> BlackBoxEvent) {
        record(make(), scope: nil)
    }

    public func scoped(to scope: String) -> BlackBoxChannel {
        BlackBoxChannel(box: self, scope: scope)
    }

    func record(_ make: @autoclosure () -> BlackBoxEvent, scope: String?) {
        guard enabled.load(ordering: .relaxed) else { return }
        let began = clock()
        let nowMs = Self.milliseconds(from: startNanos, to: began)
        guard nowMs >= pausedUntilMs.load(ordering: .relaxed) else {
            skipped.add(1, ordering: .relaxed)
            return
        }
        let entry = BlackBoxEntry(t: nowMs, event: make(), scope: scope)
        let applied: Void? = state.withLockIfAvailable { state in
            state.entries.append(entry)
            state.encodedBytes += entry.encodedBytes
            state.plainBytes += entry.plainBytes
            state.trim(nowMs: nowMs, limits)
            let cost = clock() &- began
            guard cost > UInt64(limits.eventBudgetMicros) * 1_000 else {
                state.strikes = 0
                return
            }
            state.stats.overruns += 1
            state.strikes += 1
            let shed = state.entries.count / 2
            state.stats.evicted += shed
            state.evict(shed)
            if state.strikes >= limits.strikesToPause {
                state.strikes = 0
                state.stats.pauses += 1
                pausedUntilMs.store(nowMs + limits.pauseMs, ordering: .relaxed)
            }
        }
        if applied == nil { skipped.add(1, ordering: .relaxed) } else { revision.add(1, ordering: .relaxed) }
    }

    public func snapshot(now: Date = Date()) -> BlackBoxSnapshot {
        let nowMs = Self.milliseconds(from: startNanos, to: clock())
        let kept = state.withLock { state -> State in
            state.trim(nowMs: nowMs, limits)
            return state
        }
        let (entries, stats, baseline) = (kept.entries, kept.stats, kept.baseline)
        var reported = stats
        reported.skipped = skipped.load(ordering: .relaxed)
        return BlackBoxSnapshot(platform: platform, capturedAt: now, durationMs: nowMs, limits: limits, stats: reported, entries: entries, baseline: baseline)
    }

    public var footprint: BlackBoxFootprint {
        state.withLock { BlackBoxFootprint(events: $0.entries.count, encodedBytes: $0.encodedBytes, memoryBytes: $0.encodedBytes + $0.plainBytes) }
    }

    public func clear() {
        state.withLock { $0 = State() }
    }

    public func flush() async {
        guard let store else { return }
        await store.write(snapshot())
    }

    public func startCheckpointing(every interval: Duration = .seconds(5)) {
        guard store != nil else { return }
        checkpointer.withLock { task in
            guard task == nil else { return }
            task = Task.detached(priority: .utility) { [self] in
                var saved = 0
                while !Task.isCancelled {
                    try? await Task.sleep(for: interval)
                    let current = revision.load(ordering: .relaxed)
                    guard current != saved else { continue }
                    saved = current
                    await flush()
                }
            }
        }
    }

    public func stopCheckpointing() {
        checkpointer.withLock { task in
            task?.cancel()
            task = nil
        }
    }

    public func flushInBackground() {
        guard store != nil else { return }
        Task.detached(priority: .utility) { [self] in await flush() }
    }

    static func milliseconds(from start: UInt64, to now: UInt64) -> Int {
        Int(now &- start) / 1_000_000
    }
}

public struct BlackBoxFootprint: Sendable, Equatable {
    public var events: Int
    public var encodedBytes: Int
    public var memoryBytes: Int
}
