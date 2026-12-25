import Foundation

public enum ReportLimits {
    public static let sentenceScalars = 2_000
    public static let deviceScalars = 128
    public static let appVersionScalars = 64
    public static let blackBoxBytes = 1_024 * 1_024
    public static let chatBytes = 256 * 1_024
    public static let screenshotBytes = 3_670_016
    public static let screenshotLongEdge = 1_600
    public static let maxUnsent = 10
    public static let maxSent = 20
    public static let sentRetention: TimeInterval = 30 * 86_400
}

extension String {
    func cappedScalars(_ limit: Int) -> String {
        var total = 0
        var result = ""
        for character in self {
            total += character.unicodeScalars.count
            guard total <= limit else { break }
            result.append(character)
        }
        return result
    }
}
