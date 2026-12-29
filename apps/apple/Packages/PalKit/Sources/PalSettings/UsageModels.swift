import Foundation
import PalProtocol

public struct UsageMeter: Identifiable, Sendable, Equatable, Codable {
    public let id: String
    public let title: String
    public let usedPercent: Double
    public let resetsAt: Date?
    public let isModelScoped: Bool

    public init(window: SettingsWire.UsageWindow, accountID: String) {
        id = "\(accountID)/\(window.label)"
        title = Self.title(for: window.label)
        usedPercent = window.usedPercent.isFinite ? min(100, max(0, window.usedPercent)) : 0
        resetsAt = window.resetsAt.flatMap(UsageClock.parse)
        isModelScoped = window.scope == "model"
    }

    public var fraction: Double { usedPercent / 100 }

    public var percentText: String {
        if usedPercent > 0, usedPercent < 0.5 { return "<1%" }
        return "\(Int(usedPercent.rounded()))%"
    }

    public var isExhausted: Bool { usedPercent >= 100 }

    public func resetText(now: Date, bundle: Bundle = .main) -> String? {
        resetsAt.map { UsageClock.resetText(until: $0, now: now, bundle: bundle) }
    }

    public func displayTitle(bundle: Bundle = .main) -> String {
        switch title {
        case "Session usage limit": dateWords("Session usage limit", bundle)
        case "Weekly usage limit": dateWords("Weekly usage limit", bundle)
        case "Daily usage limit": dateWords("Daily usage limit", bundle)
        case "Monthly usage limit": dateWords("Monthly usage limit", bundle)
        case "Hourly usage limit": dateWords("Hourly usage limit", bundle)
        default: title
        }
    }

    private static let limitWindows: Set<String> = ["Session", "Weekly", "Daily", "Monthly", "Hourly"]

    private static func title(for label: String) -> String {
        limitWindows.contains(label) ? "\(label) usage limit" : label
    }
}

public enum UsageClock {
    public static func parse(_ text: String) -> Date? {
        (try? Date.ISO8601FormatStyle(includingFractionalSeconds: true).parse(text))
            ?? (try? Date.ISO8601FormatStyle().parse(text))
    }

    public static func resetText(until date: Date, now: Date, bundle: Bundle = .main) -> String {
        let seconds = date.timeIntervalSince(now)
        guard seconds >= 60 else { return dateWords("Resets soon", bundle) }
        let minutes = Int((seconds / 60).rounded(.up))
        if minutes < 60 {
            return minutes == 1 ? dateWords("Resets in \(minutes) minute", bundle) : dateWords("Resets in \(minutes) minutes", bundle)
        }
        let hours = Int(seconds / 3600)
        if hours < 24 {
            return hours == 1 ? dateWords("Resets in \(hours) hour", bundle) : dateWords("Resets in \(hours) hours", bundle)
        }
        let days = hours / 24
        return days == 1 ? dateWords("Resets in \(days) day", bundle) : dateWords("Resets in \(days) days", bundle)
    }
}

public struct UsageSpend: Sendable, Equatable, Codable {
    public let periodDays: Int
    public let usd: Double?
    public let tokens: Int

    public init(_ spend: SettingsWire.Spend) {
        periodDays = spend.periodDays
        usd = spend.usd
        tokens = spend.inputTokens + spend.outputTokens
    }

    public var title: String { title(bundle: .main) }

    public func title(bundle: Bundle) -> String {
        periodDays == 1 ? dateWords("Spend, last \(periodDays) day", bundle) : dateWords("Spend, last \(periodDays) days", bundle)
    }

    public func valueText(locale: Locale = .current, bundle: Bundle = .main) -> String {
        if let usd {
            let price = FloatingPointFormatStyle<Double>.Currency(code: "USD", locale: locale)
            return usd > 0 && usd < 0.01 ? "<\(0.01.formatted(price))" : usd.formatted(price)
        }
        return tokens == 0 ? dateWords("No usage", bundle) : Self.tokenText(tokens, bundle: bundle)
    }

    public var hasActivity: Bool { tokens > 0 || (usd ?? 0) > 0 }

    public var detailText: String? {
        guard usd != nil, tokens > 0 else { return nil }
        return Self.tokenText(tokens, bundle: .main)
    }

    private static func tokenText(_ tokens: Int, bundle: Bundle) -> String {
        dateWords("\(compact(tokens)) tokens", bundle)
    }

    private static func compact(_ tokens: Int) -> String {
        tokens.formatted(.number.notation(.compactName).precision(.fractionLength(0...1)))
    }
}

public struct UsageAccount: Identifiable, Sendable, Equatable, Codable {
    public enum Kind: String, Sendable, Equatable, Codable {
        case subscription
        case apiKey = "api_key"
    }

    public enum Standing: Sendable, Equatable, Codable {
        case ready
        case limited
        case unknown
        case unavailable
    }

    public let id: String
    public let provider: String
    public let providerTitle: String
    public let accountLabel: String?
    public let plan: String?
    public let kind: Kind
    public let standing: Standing
    public let isActive: Bool
    public let meters: [UsageMeter]
    public let spend: UsageSpend?
    public let note: String?

    public init(_ subscription: SettingsWire.Subscription) {
        id = subscription.id
        provider = subscription.provider
        providerTitle = subscription.providerLabel
        accountLabel = subscription.accountLabel
        plan = subscription.plan
        kind = Kind(rawValue: subscription.kind) ?? .apiKey
        standing = switch subscription.state {
        case "ready": .ready
        case "limited": .limited
        case "unavailable": .unavailable
        default: .unknown
        }
        isActive = subscription.active
        meters = subscription.windows.map { UsageMeter(window: $0, accountID: subscription.id) }
        spend = subscription.spend.map(UsageSpend.init).flatMap { $0.hasActivity ? $0 : nil }
        note = Self.note(for: subscription, kind: kind)
    }

    public var title: String {
        guard let plan, !plan.isEmpty else { return providerTitle }
        return "\(providerTitle) \(plan)"
    }

    public var hasNoLimits: Bool { meters.isEmpty && kind == .apiKey && standing != .unavailable }

    public var headlineMeter: UsageMeter? {
        meters.filter { !$0.isModelScoped }.max { $0.usedPercent < $1.usedPercent }
    }

    public var headline: Double? { headlineMeter?.usedPercent }

    public enum Badge: Sendable, Equatable {
        case subscription
        case limitReached
        case billedByUsage
    }

    public var badge: Badge? {
        if standing == .limited { return .limitReached }
        switch kind {
        case .subscription: return .subscription
        case .apiKey: return standing == .unavailable ? nil : .billedByUsage
        }
    }

    private static func note(for subscription: SettingsWire.Subscription, kind: Kind) -> String? {
        guard subscription.windows.isEmpty else { return nil }
        if kind == .apiKey, subscription.state == "unknown" { return nil }
        return subscription.unavailableReason
    }
}

public struct UsageHeadline: Sendable, Equatable {
    public let account: UsageAccount
    public let meter: UsageMeter
}

public struct UsageOverview: Sendable, Equatable, Codable {
    public let accounts: [UsageAccount]

    public init(_ subscriptions: [SettingsWire.Subscription]) {
        accounts = subscriptions.map(UsageAccount.init)
    }

    public var headlineSource: UsageHeadline? {
        accounts
            .filter { $0.kind == .subscription }
            .compactMap { account in account.headlineMeter.map { UsageHeadline(account: account, meter: $0) } }
            .max { $0.meter.usedPercent < $1.meter.usedPercent }
    }

    public var headlinePercent: Double? { headlineSource?.meter.usedPercent }

    public var headlineText: String? {
        headlinePercent.map { UsageMeter.percentText(for: $0) }
    }
}

extension UsageMeter {
    public static func percentText(for percent: Double) -> String {
        UsageMeter(window: SettingsWire.UsageWindow(label: "", usedPercent: percent), accountID: "").percentText
    }
}

func dateWords(_ key: String.LocalizationValue, _ bundle: Bundle) -> String {
    String(localized: key, table: "DateWords", bundle: bundle)
}
