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
    public init(policy: DialPolicy = .standard, jitter: @escaping @Sendable () -> Double = { Double.random(in: 0.5...1.0) }) {}

    public var consecutiveFailures: Int { 0 }

    public func run<Value: Sendable>(
        countsAsFault: @Sendable (any Error) -> Bool = { _ in true },
        _ operation: @Sendable () async throws -> Value
    ) async throws -> Value {
        try await operation()
    }
}
