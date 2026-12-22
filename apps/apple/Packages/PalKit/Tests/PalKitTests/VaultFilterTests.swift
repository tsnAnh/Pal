import Foundation
import PalProtocol
import PalSettings
import Testing

private func entry(_ id: String, _ kind: String, _ label: String, origin: String? = nil, identifier: String? = nil) throws -> VaultEntry {
    var object: [String: String] = ["id": id, "kind": kind, "label": label, "backend": "local"]
    object["origin"] = origin
    object["identifier"] = identifier
    let data = try JSONSerialization.data(withJSONObject: object)
    return VaultEntry(try SettingsWire.decoder.decode(SettingsWire.VaultItem.self, from: data))
}

@Suite("Vault filter")
struct VaultFilterTests {
    private static func sample() throws -> [VaultEntry] {
        [
            try entry("1", "login", "GitHub", origin: "https://github.com", identifier: "Taylor"),
            try entry("2", "login", "Café", origin: "https://cafe.example.com", identifier: "me@example.com"),
            try entry("3", "api_key", "OpenRouter API key"),
            try entry("4", "payment", "Visa ending 4242"),
            try entry("5", "mystery", "Unknown"),
        ]
    }

    @Test func emptyListCountsZeroEverywhereAndShowsNothing() {
        let counts = VaultFilter.counts(in: [])
        #expect(counts.count == VaultFilter.allCases.count)
        #expect(counts.values.allSatisfy { $0 == 0 })
        #expect(VaultFilter.all.visible(in: [], matching: "x").isEmpty)
    }

    @Test func countsKeepKindsWithZeroAndCountUnknownKindsOnlyUnderAll() throws {
        let counts = VaultFilter.counts(in: try Self.sample())
        #expect(counts[.all] == 5)
        #expect(counts[.logins] == 2)
        #expect(counts[.apiKeys] == 1)
        #expect(counts[.payments] == 1)
        #expect(counts[.contact] == 0)
    }

    @Test func filterWithoutQueryKeepsOnlyItsKind() throws {
        let entries = try Self.sample()
        #expect(VaultFilter.logins.visible(in: entries, matching: "").map(\.id) == ["1", "2"])
        #expect(VaultFilter.all.visible(in: entries, matching: "").count == 5)
        #expect(VaultFilter.contact.visible(in: entries, matching: "").isEmpty)
    }

    @Test func queryNarrowsByTitleOrSubtitleIgnoringCaseAndDiacritics() throws {
        let entries = try Self.sample()
        #expect(VaultFilter.all.visible(in: entries, matching: "github").map(\.id) == ["1"])
        #expect(VaultFilter.all.visible(in: entries, matching: "cafe").map(\.id) == ["2"])
        #expect(VaultFilter.all.visible(in: entries, matching: "me@example").map(\.id) == ["2"])
    }

    @Test func whitespaceOnlyQueryDoesNotNarrowAndFilterStillApplies() throws {
        let entries = try Self.sample()
        #expect(VaultFilter.apiKeys.visible(in: entries, matching: "   ").map(\.id) == ["3"])
        #expect(VaultFilter.logins.visible(in: entries, matching: "visa").isEmpty)
    }
}
