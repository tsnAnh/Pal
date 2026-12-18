import Foundation

public struct DialPolicy: Sendable, Equatable {
    public var base: Duration
    public var ceiling: Duration
    public var healthyConcurrency: Int
    public var probeConcurrency: Int

    public init(
        base: Duration = .seconds(1),
        ceiling: Duration = .seconds(30),
        healthyConcurrency: Int = 3,
        probeConcurrency: Int = 1
    ) {
        self.base = base
        self.ceiling = ceiling
        self.healthyConcurrency = max(1, healthyConcurrency)
        self.probeConcurrency = max(1, probeConcurrency)
    }

    public static let standard = DialPolicy()
}

public actor DialGate {
    private struct Waiter {
        let id: UUID
        let continuation: CheckedContinuation<Void, any Error>
    }

    private let policy: DialPolicy
    private let jitter: @Sendable () -> Double
    private let clock = ContinuousClock()
    private var failures = 0
    private var retryAt: ContinuousClock.Instant
    private var active = 0
    private var waiters: [Waiter] = []
    private var timer: Task<Void, Never>?

    public init(policy: DialPolicy = .standard, jitter: @escaping @Sendable () -> Double = { Double.random(in: 0.5...1.0) }) {
        self.policy = policy
        self.jitter = jitter
        retryAt = clock.now
    }

    public var consecutiveFailures: Int { failures }

    public func run<Value: Sendable>(
        countsAsFault: @Sendable (any Error) -> Bool = DialGate.countsAgainstTheGateway,
        _ operation: @Sendable () async throws -> Value
    ) async throws -> Value {
        try await admit()
        do {
            let value = try await operation()
            release(healthy: true)
            return value
        } catch {
            release(healthy: countsAsFault(error) ? false : nil)
            throw error
        }
    }

    public static func countsAgainstTheGateway(_ error: any Error) -> Bool {
        switch error {
        case is URLError:
            true
        case let transport as GatewayTransportError:
            switch transport {
            case .timedOut: true
            case .closed(let reason):
                switch reason {
                case .lost, .tryAgainLater, .other: true
                case .normal, .unauthorized, .forbidden: false
                }
            case .handshakeRejected(let status): status >= 500 || status == 429
            default: false
            }
        default:
            false
        }
    }

    private var limit: Int { failures == 0 ? policy.healthyConcurrency : policy.probeConcurrency }

    private var canEnter: Bool { clock.now >= retryAt && active < limit }

    private func admit() async throws {
        try Task.checkCancellation()
        if waiters.isEmpty, canEnter {
            active += 1
            return
        }
        let id = UUID()
        try await withTaskCancellationHandler {
            try await withCheckedThrowingContinuation { (continuation: CheckedContinuation<Void, any Error>) in
                waiters.append(Waiter(id: id, continuation: continuation))
                armTimer()
            }
        } onCancel: {
            Task { await self.abandon(id) }
        }
        if Task.isCancelled {
            release(healthy: nil)
            throw CancellationError()
        }
    }

    private func abandon(_ id: UUID) {
        guard let index = waiters.firstIndex(where: { $0.id == id }) else { return }
        waiters.remove(at: index).continuation.resume(throwing: CancellationError())
    }

    private func release(healthy: Bool?) {
        active = max(0, active - 1)
        switch healthy {
        case true?:
            failures = 0
            retryAt = clock.now
        case false?:
            failures += 1
            retryAt = clock.now + backoff(after: failures)
        case nil:
            break
        }
        drain()
    }

    private func backoff(after failures: Int) -> Duration {
        var wait = policy.base
        for _ in 1..<max(failures, 1) where wait < policy.ceiling { wait *= 2 }
        return min(wait, policy.ceiling) * min(max(jitter(), 0), 1)
    }

    private func drain() {
        while let first = waiters.first, canEnter {
            waiters.removeFirst()
            active += 1
            first.continuation.resume()
        }
        armTimer()
    }

    private func armTimer() {
        timer?.cancel()
        timer = nil
        guard !waiters.isEmpty, clock.now < retryAt else { return }
        let target = retryAt
        timer = Task {
            try? await clock.sleep(until: target)
            if !Task.isCancelled { await self.drain() }
        }
    }
}
