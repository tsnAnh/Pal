import PalSettings
import Testing

@Suite("Settings search matcher")
struct SettingsSearchTests {
    private let terms = ["Model providers", "Providers", "API key"]

    @Test func anEmptyOrBlankQueryMatchesEverything() {
        #expect(SettingsSearch.matches("", terms: terms))
        #expect(SettingsSearch.matches("  \n", terms: []))
    }

    @Test func aQueryMatchesAnyTermBySubstringIgnoringCaseAndDiacritics() {
        #expect(SettingsSearch.matches("provid", terms: terms))
        #expect(SettingsSearch.matches("API", terms: terms))
        #expect(SettingsSearch.matches("modèl", terms: terms))
    }

    @Test func surroundingWhitespaceDoesNotChangeTheResult() {
        #expect(SettingsSearch.matches("  key ", terms: terms))
    }

    @Test func aQueryNeverMatchesAcrossTwoTerms() {
        #expect(!SettingsSearch.matches("providers api", terms: terms))
    }

    @Test func aMissingWordMatchesNothing() {
        #expect(!SettingsSearch.matches("zzq", terms: terms))
        #expect(!SettingsSearch.matches("zzq", terms: []))
    }
}
