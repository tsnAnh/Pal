import Foundation

extension Timeline {
    static func serverDate(_ timestamp: Double?) -> Date? {
        timestamp.flatMap { $0.isFinite && $0 > 0 ? Date(timeIntervalSince1970: $0) : nil }
    }
}
