import Foundation
import PalBotProfile
import Testing

@testable import Pal

@Suite("Dates and day words follow the device language")
struct DateWordLanguageTests {
    private let now = Date(timeIntervalSince1970: 1_800_000_000)

    private func strings(_ language: String) throws -> Bundle {
        try #require(Bundle.main.url(forResource: language, withExtension: "lproj").flatMap { Bundle(url: $0) })
    }

    @Test(arguments: [("vi", "Hôm qua "), ("en", "Yesterday ")])
    func yesterdayIsNamedInTheDeviceLanguage(language: String, prefix: String) throws {
        let label = ChatTimestamp.label(for: now.addingTimeInterval(-86_400), now: now, bundle: try strings(language))
        #expect(label.hasPrefix(prefix))
    }

    @Test(arguments: [("vi", "Hôm qua"), ("en", "Yesterday")])
    func theBotListNamesYesterday(language: String, word: String) throws {
        #expect(RosterTimestamp.label(for: now.addingTimeInterval(-86_400), now: now, bundle: try strings(language)) == word)
    }

    @Test(arguments: [("vi", ["Hôm nay", "Cũ hơn"]), ("en", ["Today", "Older"])])
    func theMacLibraryHeadsItsDays(language: String, headings: [String]) throws {
        let entries = [("new", now), ("old", now.addingTimeInterval(-30 * 86_400))].map {
            LibraryEntry(id: $0.0, kind: .link, title: $0.0, kindLabel: "Link", occurredAt: $0.1)
        }
        let items = MacLibraryItems.make(entries, subtitle: { $0.kindLabel }, now: now, bundle: try strings(language))
        let shown = items.compactMap { if case .header(let header) = $0 { header.title } else { nil } }
        #expect(shown == headings)
    }

    @Test(arguments: [
        ("Today", "Hôm nay"), ("This week", "Tuần này"), ("Older", "Cũ hơn"), ("now", "bây giờ"), ("%lldm", "%lld phút"),
        ("%lldh", "%lld giờ"), ("%lldd", "%lld ngày"), ("%lldw", "%lld tuần"), ("%lldmo", "%lld tháng"), ("%lldy", "%lld năm"),
    ])
    func theLibrarySectionsAndCardAgesHaveBothLanguages(word: String, vietnamese: String) throws {
        #expect(try strings("vi").localizedString(forKey: word, value: nil, table: "DateWords") == vietnamese)
        #expect(try strings("en").localizedString(forKey: word, value: nil, table: "DateWords") == word)
    }
}
