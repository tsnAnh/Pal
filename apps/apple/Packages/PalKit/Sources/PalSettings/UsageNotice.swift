import Foundation

public struct UsageNotice: Sendable, Equatable {
    public static let warningStep = 75
    public static let criticalStep = 90
    public static let limitStep = 100
    public static let thresholds = [warningStep, criticalStep, limitStep]

    public let meterID: String
    public let windowName: String?
    public let percent: Int
    public let step: Int
    public let resetsAt: Date?

    public init?(_ overview: UsageOverview) {
        let candidates = overview.accounts
            .filter { $0.kind == .subscription }
            .flatMap(\.meters)
            .filter { !$0.isModelScoped }
        guard let worst = candidates.max(by: { $0.usedPercent < $1.usedPercent }),
              let step = Self.thresholds.last(where: { worst.usedPercent >= Double($0) })
        else { return nil }
        meterID = worst.id
        windowName = Self.windowName(of: worst.title)
        percent = min(100, Int(worst.usedPercent.rounded(.down)))
        self.step = step
        resetsAt = worst.resetsAt
    }

    public func headline(bundle: Bundle = .main) -> String {
        guard let windowName else { return "You're at \(percent)% of your usage limit." }
        let share = "\(percent)%"
        let window = Self.localizedWindow(windowName, bundle: bundle)
        return dateWords("You're at \(share) of your \(window) usage limit.", bundle)
    }

    public func resetLine(now: Date, bundle: Bundle = .main) -> String? {
        guard let resetsAt else { return nil }
        let seconds = resetsAt.timeIntervalSince(now)
        guard seconds >= 60 else { return dateWords("It resets soon.", bundle) }
        let minutes = Int((seconds / 60).rounded(.up))
        if minutes < 60 {
            return minutes == 1 ? dateWords("It resets in \(minutes) minute.", bundle) : dateWords("It resets in \(minutes) minutes.", bundle)
        }
        let hours = Int(seconds / 3600)
        if hours < 24 {
            return hours == 1 ? dateWords("It resets in \(hours) hour.", bundle) : dateWords("It resets in \(hours) hours.", bundle)
        }
        let days = hours / 24
        return days == 1 ? dateWords("It resets in \(days) day.", bundle) : dateWords("It resets in \(days) days.", bundle)
    }

    private static func localizedWindow(_ name: String, bundle: Bundle) -> String {
        switch name {
        case "session": dateWords("session", bundle)
        case "weekly": dateWords("weekly", bundle)
        case "daily": dateWords("daily", bundle)
        case "monthly": dateWords("monthly", bundle)
        case "hourly": dateWords("hourly", bundle)
        default: name
        }
    }

    private static func windowName(of title: String) -> String? {
        let suffix = " usage limit"
        guard title.hasSuffix(suffix) else { return nil }
        return String(title.dropLast(suffix.count)).lowercased()
    }
}

public struct UsageNoticeDismissal: Sendable, Equatable, Codable {
    public static let sameCycleSlack: TimeInterval = 3600

    public let meterID: String
    public let step: Int
    public let resetsAt: Date?

    public init(_ notice: UsageNotice) {
        meterID = notice.meterID
        step = notice.step
        resetsAt = notice.resetsAt
    }

    public func suppresses(_ notice: UsageNotice) -> Bool {
        guard notice.meterID == meterID, notice.step <= step else { return false }
        switch (resetsAt, notice.resetsAt) {
        case let (dismissed?, current?): return current.timeIntervalSince(dismissed) <= Self.sameCycleSlack
        default: return true
        }
    }
}

public struct UsageNoticeStore {
    public static let keyPrefix = "hermes.usage.notice.dismissed."

    private let defaults: UserDefaults
    private let key: String

    public init(defaults: UserDefaults = .standard, account: String) {
        self.defaults = defaults
        key = Self.keyPrefix + account
    }

    public var dismissal: UsageNoticeDismissal? {
        defaults.data(forKey: key).flatMap { try? JSONDecoder().decode(UsageNoticeDismissal.self, from: $0) }
    }

    public func dismiss(_ notice: UsageNotice) {
        guard let data = try? JSONEncoder().encode(UsageNoticeDismissal(notice)) else { return }
        defaults.set(data, forKey: key)
    }

    public func visible(_ notice: UsageNotice?) -> UsageNotice? {
        guard let notice else { return nil }
        return dismissal?.suppresses(notice) == true ? nil : notice
    }
}
