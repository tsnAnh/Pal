import Foundation

public struct BlackBoxSnapshot: Sendable, Equatable, Codable {
    public static let currentVersion = 1

    public var version: Int
    public var platform: String
    public var capturedAt: Date
    public var durationMs: Int
    public var limits: BlackBoxLimits
    public var stats: BlackBoxStats
    public var entries: [BlackBoxEntry]
    public var marks: [BlackBoxMark]

    public init(
        platform: String,
        capturedAt: Date,
        durationMs: Int,
        limits: BlackBoxLimits,
        stats: BlackBoxStats,
        entries: [BlackBoxEntry],
        thresholds: BlackBoxThresholds = .standard
    ) {
        version = Self.currentVersion
        self.platform = platform
        self.capturedAt = capturedAt
        self.durationMs = durationMs
        self.limits = limits
        self.stats = stats
        self.entries = entries
        marks = BlackBoxMarks.analyze(entries, endMs: durationMs, thresholds: thresholds)
    }

    public enum DecodeError: Error, Equatable {
        case unsupportedVersion(Int)
    }

    public func encoded() throws -> Data {
        try Self.encoder.encode(self)
    }

    public static func decode(_ data: Data) throws -> BlackBoxSnapshot {
        struct Header: Decodable { var version: Int }
        let header = try decoder.decode(Header.self, from: data)
        guard header.version >= 1, header.version <= currentVersion else { throw DecodeError.unsupportedVersion(header.version) }
        return try decoder.decode(BlackBoxSnapshot.self, from: data)
    }

    public func replayedMarks(thresholds: BlackBoxThresholds = .standard) -> [BlackBoxMark] {
        BlackBoxMarks.analyze(entries, endMs: durationMs, thresholds: thresholds)
    }

    private static var encoder: JSONEncoder {
        let encoder = JSONEncoder()
        encoder.dateEncodingStrategy = .secondsSince1970
        encoder.outputFormatting = [.sortedKeys]
        return encoder
    }

    private static var decoder: JSONDecoder {
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .secondsSince1970
        return decoder
    }
}
