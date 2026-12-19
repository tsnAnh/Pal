import Foundation
import os

@MainActor
final class ChatTimestampCache {
    static let shared = ChatTimestampCache()

    private static let capacity = 1024

    private static let invalidations: [Notification.Name] = [
        NSLocale.currentLocaleDidChangeNotification,
        .NSSystemTimeZoneDidChange,
        .NSCalendarDayChanged,
        .NSSystemClockDidChange,
    ]

    private let epoch = OSAllocatedUnfairLock(initialState: 0)
    private var seenEpoch = 0
    private var expires = Date.distantPast
    private var labels: [Key: String] = [:]

    enum Style {
        case separator
        case clock
    }

    private struct Key: Hashable {
        let date: Date
        let style: Style
    }

    private init() {
        for name in Self.invalidations {
            NotificationCenter.default.addObserver(forName: name, object: nil, queue: nil) { [epoch] _ in
                epoch.withLock { $0 += 1 }
            }
        }
    }

    func label(for date: Date, style: Style = .separator) -> String {
        let now = Date()
        let current = epoch.withLock { $0 }
        if current != seenEpoch || now >= expires {
            seenEpoch = current
            labels.removeAll(keepingCapacity: true)
            expires = Self.nextMidnight(after: now)
        }
        let key = Key(date: date, style: style)
        if let hit = labels[key] { return hit }
        let made = switch style {
        case .separator: ChatTimestamp.label(for: date, now: now)
        case .clock: ClockTime.label(for: date)
        }
        if labels.count >= Self.capacity { labels.removeAll(keepingCapacity: true) }
        labels[key] = made
        return made
    }

    private static func nextMidnight(after now: Date) -> Date {
        Calendar.current.nextDate(after: now, matching: DateComponents(hour: 0, minute: 0, second: 0), matchingPolicy: .nextTime) ?? .distantPast
    }
}
