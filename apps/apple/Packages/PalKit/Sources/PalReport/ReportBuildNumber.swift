import Foundation

public struct ReportBuildNumber: Sendable, Hashable, Comparable {
    private let parts: [Int]

    public init?(_ text: String) {
        let pieces = text.split(separator: ".", omittingEmptySubsequences: false)
        guard !pieces.isEmpty else { return nil }
        var parsed: [Int] = []
        for piece in pieces {
            guard !piece.isEmpty, piece.utf8.allSatisfy({ (48...57).contains($0) }), let value = Int(piece) else { return nil }
            parsed.append(value)
        }
        parts = parsed
    }

    public static func isNewer(_ running: String, than reported: String) -> Bool {
        guard let running = ReportBuildNumber(running), let reported = ReportBuildNumber(reported) else { return false }
        return running > reported
    }

    public static func < (lhs: ReportBuildNumber, rhs: ReportBuildNumber) -> Bool {
        for index in 0..<max(lhs.parts.count, rhs.parts.count) {
            let left = index < lhs.parts.count ? lhs.parts[index] : 0
            let right = index < rhs.parts.count ? rhs.parts[index] : 0
            if left != right { return left < right }
        }
        return false
    }

    public static func == (lhs: ReportBuildNumber, rhs: ReportBuildNumber) -> Bool {
        !(lhs < rhs) && !(rhs < lhs)
    }

    public func hash(into hasher: inout Hasher) {
        var trimmed = parts
        while trimmed.last == 0 { trimmed.removeLast() }
        hasher.combine(trimmed)
    }
}
