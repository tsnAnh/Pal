import Foundation

public enum UsageMeterLevel: Sendable, Equatable {
    case neutral
    case warning
    case critical

    public init(percent: Double) {
        if percent >= Double(UsageNotice.criticalStep) {
            self = .critical
        } else if percent >= Double(UsageNotice.warningStep) {
            self = .warning
        } else {
            self = .neutral
        }
    }
}

public struct UsageTileSummary: Sendable, Equatable {
    public let percent: Double

    public init(percent: Double) {
        self.percent = percent.isFinite ? min(100, max(0, percent)) : 0
    }

    public init?(_ overview: UsageOverview) {
        guard let headline = overview.headlinePercent else { return nil }
        self.init(percent: headline)
    }

    public var level: UsageMeterLevel { UsageMeterLevel(percent: percent) }
    public var fraction: Double { percent / 100 }
    public var isLimitReached: Bool { percent >= Double(UsageNotice.limitStep) }

    public var text: String {
        isLimitReached ? String(localized: "Limit reached") : String(localized: "\(UsageMeter.percentText(for: percent)) used")
    }
}

public struct VaultTileSummary: Sendable, Equatable {
    public let logins: Int
    public let cards: Int

    public init(entries: [VaultEntry]) {
        logins = entries.filter { $0.kind == .login }.count
        cards = entries.filter { $0.kind == .payment }.count
    }

    public var text: String {
        var parts: [String] = []
        if logins > 0 { parts.append(logins == 1 ? String(localized: "1 login") : String(localized: "\(logins) logins")) }
        if cards > 0 { parts.append(cards == 1 ? String(localized: "1 card") : String(localized: "\(cards) cards")) }
        return parts.isEmpty ? String(localized: "Nothing saved yet") : parts.joined(separator: ", ")
    }
}

public struct NotificationsTileSummary: Sendable, Equatable {
    public let enabled: Int
    public let total: Int

    public init(botNames: [String], flags: [String: Bool]) {
        total = botNames.count
        enabled = botNames.filter { flags[$0] ?? true }.count
    }

    public var text: String {
        if total == 0 { return String(localized: "No bots yet") }
        return enabled == 1 ? String(localized: "From 1 bot") : String(localized: "From \(enabled) bots")
    }
}
