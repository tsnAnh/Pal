import SwiftUI

enum TimeZoneCatalog {
    static let identifiers = TimeZone.knownTimeZoneIdentifiers.sorted()

    static func matching(_ query: String) -> [String] {
        let needle = query.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !needle.isEmpty else { return identifiers }
        return identifiers.filter { TimeZoneNames.display($0).localizedStandardContains(needle) }
    }
}

extension SettingsHub {
    var timeZoneAutomaticBinding: Binding<Bool> {
        Binding(get: { self.timeZoneIsAutomatic }, set: { enabled in Task { await self.setTimeZoneAutomatic(enabled) } })
    }

    var timeZoneBinding: Binding<String> {
        Binding(get: { self.timeZoneDisplay }, set: { identifier in Task { await self.setTimeZone(identifier) } })
    }
}
