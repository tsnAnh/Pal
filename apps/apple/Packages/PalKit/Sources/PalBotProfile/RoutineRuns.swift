import Foundation
import PalProtocol

public enum RoutineRunOutcome: Sendable, Equatable, Codable {
    case running
    case sent
    case silent
    case failed(reason: String?)
    case notDelivered
    case cancelled
    case unclear

    private static let byDelivery: [String: RoutineRunOutcome] = ["sent": .sent, "silent": .silent, "not_sent": .notDelivered]

    init(status: String, delivery: String?, reason: String?) {
        switch status {
        case "running": self = .running
        case "cancelled": self = .cancelled
        case "failed":
            let trimmed = reason?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
            self = .failed(reason: trimmed.isEmpty ? nil : trimmed)
        case "succeeded": self = delivery.flatMap { Self.byDelivery[$0] } ?? .unclear
        default: self = .unclear
        }
    }
}

public struct RoutineRun: Identifiable, Sendable, Equatable, Codable {
    public let id: String
    public let outcome: RoutineRunOutcome
    public let scheduledAt: Date?
    public let startedAt: Date?
    public let duration: TimeInterval?
    public let hasOutput: Bool

    public var time: Date? { scheduledAt ?? startedAt }

    public init(id: String, outcome: RoutineRunOutcome, scheduledAt: Date?, startedAt: Date?, duration: TimeInterval?, hasOutput: Bool) {
        self.id = id
        self.outcome = outcome
        self.scheduledAt = scheduledAt
        self.startedAt = startedAt
        self.duration = duration
        self.hasOutput = hasOutput
    }

    init(_ wire: CronRunWire) {
        self.init(
            id: wire.runID,
            outcome: RoutineRunOutcome(status: wire.status, delivery: wire.delivery, reason: wire.reason),
            scheduledAt: wire.scheduledAt.flatMap(LibraryTimestamp.parse),
            startedAt: wire.startedAt.flatMap(LibraryTimestamp.parse),
            duration: wire.durationSeconds,
            hasOutput: wire.hasOutput ?? false
        )
    }
}

public struct RoutineRunOutput: Sendable, Equatable {
    public let text: String
    public let truncated: Bool

    public init(text: String, truncated: Bool) {
        self.text = text
        self.truncated = truncated
    }
}

public enum RoutineRunOutputError: Error, Sendable, Equatable {
    case notKept
}

extension RoutineService {
    public func history(routine id: String, profile: String) async throws -> [RoutineRun] {
        let result = try await manage(profile, ["action": "history", "name": .string(id)])
        guard result.success == true, result.error == nil else { throw RoutineError.failed }
        return (result.runs ?? []).map(RoutineRun.init)
    }

    public func output(run: String, routine id: String, profile: String) async throws -> RoutineRunOutput {
        let result = try await manage(profile, ["action": "history_output", "name": .string(id), "run_id": .string(run)])
        if result.success == true, let text = result.output {
            return RoutineRunOutput(text: text, truncated: result.truncated ?? false)
        }
        if result.reason == "no_output" { throw RoutineRunOutputError.notKept }
        throw RoutineError.failed
    }
}

public struct RoutineRunClock: Sendable, Equatable {
    public let routineZone: TimeZone
    public let viewerZone: TimeZone
    public let locale: Locale

    public init(routineZoneID: String?, viewerZone: TimeZone = .current, locale: Locale = .current) {
        self.viewerZone = viewerZone
        routineZone = routineZoneID.flatMap(TimeZone.init(identifier:)) ?? viewerZone
        self.locale = locale
    }

    public func routineTime(_ date: Date) -> String {
        format(date, in: routineZone)
    }

    public func viewerTime(_ date: Date) -> String? {
        viewerOffset(at: date) == 0 ? nil : format(date, in: viewerZone)
    }

    public func viewerOffset(at date: Date) -> Int {
        viewerZone.secondsFromGMT(for: date) - routineZone.secondsFromGMT(for: date)
    }

    public func offsetAmount(at date: Date) -> String {
        Duration.seconds(abs(viewerOffset(at: date)))
            .formatted(Duration.UnitsFormatStyle(allowedUnits: [.hours, .minutes], width: .wide).locale(locale))
    }

    public func duration(_ seconds: TimeInterval) -> String {
        Duration.seconds(max(1, Int(seconds.rounded())))
            .formatted(Duration.UnitsFormatStyle(allowedUnits: [.hours, .minutes, .seconds], width: .wide).locale(locale))
    }

    private func format(_ date: Date, in zone: TimeZone) -> String {
        var calendar = Calendar(identifier: .gregorian)
        calendar.locale = locale
        calendar.timeZone = zone
        let style = Date.FormatStyle(date: nil, time: nil, locale: locale, calendar: calendar, timeZone: zone)
        let day = date.formatted(style.weekday(.short).day().month(.twoDigits))
        let time = date.formatted(style.hour().minute())
        return "\(day) · \(time)"
    }
}
