import Foundation

public enum SettingsSearch {
    public static func needle(_ query: String) -> String {
        query.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    public static func matches(_ query: String, terms: [String]) -> Bool {
        let needle = needle(query)
        return needle.isEmpty || terms.contains { $0.localizedStandardContains(needle) }
    }
}
