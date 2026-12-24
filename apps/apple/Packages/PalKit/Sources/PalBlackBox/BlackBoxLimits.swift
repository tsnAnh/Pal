import Foundation

public struct BlackBoxLimits: Sendable, Equatable, Codable {
    public var windowMs = 120_000
    public var maxEvents = 1_500
    public var maxEncodedBytes = 262_144
    public var maxMemoryBytes = 1_048_576
    public var maxPlainCharacters = 4_000
    public var eventBudgetMicros = 2_000
    public var strikesToPause = 3
    public var pauseMs = 10_000

    public init() {}

    public static let standard = BlackBoxLimits()
}

public struct BlackBoxStats: Sendable, Equatable, Codable {
    public var evicted = 0
    public var overruns = 0
    public var pauses = 0
    public var skipped = 0

    public init() {}
}
