import Foundation
import Testing

@testable import Pal

@Suite("Chat timestamps follow the device language")
struct ChatTimestampLanguageTests {
    private let now = Date(timeIntervalSince1970: 1_800_000_000)

    private func strings(_ language: String) throws -> Bundle {
        try #require(Bundle.main.url(forResource: language, withExtension: "lproj").flatMap { Bundle(url: $0) })
    }

    @Test(arguments: [("vi", "Hôm qua "), ("en", "Yesterday ")])
    func yesterdayIsNamedInTheDeviceLanguage(language: String, prefix: String) throws {
        let label = ChatTimestamp.label(for: now.addingTimeInterval(-86_400), now: now, bundle: try strings(language))
        #expect(label.hasPrefix(prefix))
    }
}
