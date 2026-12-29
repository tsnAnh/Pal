import Foundation
import PalProtocol

public struct DeviceEntry: Identifiable, Sendable, Equatable, Codable {
    public let id: String
    public let name: String
    public let kindLabel: String
    public let symbolName: String
    public let isThisDevice: Bool
    public let isOnline: Bool
    public let lastSeen: Date?

    public init(_ device: SettingsWire.Device, localDeviceID: String? = nil) {
        id = device.deviceId
        name = device.label
        let kind = Self.kinds[device.kind] ?? (label: "Device", symbol: "questionmark.square.dashed")
        kindLabel = kind.label
        symbolName = kind.symbol
        isThisDevice = device.thisDevice || (localDeviceID.map { $0 == device.deviceId } ?? false)
        isOnline = device.online
        lastSeen = UsageClock.parse(device.lastSeenAt)
    }

    public func statusText(now: Date, calendar: Calendar = .current, locale: Locale = .current, bundle: Bundle = .main) -> String {
        if isThisDevice { return String(localized: "This device", table: "DateWords", bundle: bundle) }
        if isOnline { return String(localized: "Online now", table: "DateWords", bundle: bundle) }
        guard let lastSeen else { return String(localized: "Not opened yet", table: "DateWords", bundle: bundle) }
        let sameYear = calendar.isDate(lastSeen, equalTo: now, toGranularity: .year)
        let style: Date.FormatStyle = sameYear
            ? .dateTime.month(.abbreviated).day().locale(locale)
            : .dateTime.month(.abbreviated).day().year().locale(locale)
        let opened = lastSeen.formatted(style)
        return String(localized: "Last opened \(opened)", table: "DateWords", bundle: bundle)
    }

    public func subtitle(now: Date, calendar: Calendar = .current, locale: Locale = .current) -> String {
        "\(kindLabel) · \(statusText(now: now, calendar: calendar, locale: locale))"
    }

    private static let kinds: [String: (label: String, symbol: String)] = [
        "ios": ("iOS", "iphone"),
        "mac": ("Mac", "laptopcomputer"),
        "desktop": ("Computer", "desktopcomputer"),
        "web": ("Browser", "globe"),
        "tui": ("Terminal", "terminal"),
        "cli": ("Terminal", "terminal"),
    ]

    public static func ordered(_ devices: [SettingsWire.Device], localDeviceID: String? = nil) -> [DeviceEntry] {
        devices.map { DeviceEntry($0, localDeviceID: localDeviceID) }.sorted { lhs, rhs in
            if lhs.isThisDevice != rhs.isThisDevice { return lhs.isThisDevice }
            if lhs.isOnline != rhs.isOnline { return lhs.isOnline }
            return (lhs.lastSeen ?? .distantPast) > (rhs.lastSeen ?? .distantPast)
        }
    }
}

public struct ComputerSummary: Sendable, Equatable {
    public enum Disk: Sendable, Equatable {
        case normal
        case low
        case critical
        case unknown

        init(_ disk: SettingsWire.DisplayDisk?) {
            switch disk?.level {
            case "normal": self = .normal
            case "low": self = .low
            case "critical": self = .critical
            default: self = .unknown
            }
        }

        public var text: String {
            switch self {
            case .normal: "Normal"
            case .low: "Low"
            case .critical: "Almost full"
            case .unknown: "Unavailable"
            }
        }
    }

    public let disk: Disk
    public let space: DiskSpace?

    public init(_ status: SettingsWire.DisplayStatus) {
        disk = Disk(status.disk)
        space = DiskSpace(status.disk)
    }

    public init(_ reset: SettingsWire.DisplayReset) {
        disk = Disk(reset.disk)
        space = DiskSpace(reset.disk)
    }
}

public struct DiskSpace: Sendable, Equatable {
    public let usedPct: Int
    public let freeMb: Int
    public let totalMb: Int

    init?(_ disk: SettingsWire.DisplayDisk?) {
        guard let disk, disk.totalMb > 0, disk.freeMb >= 0, disk.freeMb <= disk.totalMb else { return nil }
        usedPct = disk.usedPct
        freeMb = disk.freeMb
        totalMb = disk.totalMb
    }

    public var usedFraction: Double { Double(min(100, max(0, usedPct))) / 100 }

    public func freeText(locale: Locale = .current) -> String {
        let free = Self.quantity(megabytes: freeMb, rounding: .down, locale: locale)
        let total = Self.quantity(megabytes: totalMb, rounding: .toNearestOrAwayFromZero, locale: locale)
        return String(localized: "\(free) free of \(total)", locale: locale)
    }

    private static func quantity(megabytes: Int, rounding: FloatingPointRoundingRule, locale: Locale) -> String {
        let mb = Double(megabytes)
        guard mb >= 1024 else { return String(localized: "\(megabytes.formatted(.number.locale(locale))) MB", locale: locale) }
        let gb = mb / 1024
        guard gb >= 1024 else {
            return String(localized: "\(rounded(gb, tenths: gb < 10, rounding, locale)) GB", locale: locale)
        }
        return String(localized: "\(rounded(gb / 1024, tenths: true, rounding, locale)) TB", locale: locale)
    }

    private static func rounded(_ value: Double, tenths: Bool, _ rounding: FloatingPointRoundingRule, _ locale: Locale) -> String {
        let scale = tenths ? 10.0 : 1.0
        return ((value * scale).rounded(rounding) / scale).formatted(.number.precision(.fractionLength(0...1)).locale(locale))
    }
}
