import Foundation
import SwiftUI
import Testing

@testable import Pal

@MainActor
@Suite("System text probe")
struct SystemTextProbe {
    @Test func record() async throws {
        let label = ProcessInfo.processInfo.environment["PAL_SHOTS_LABEL"] ?? "with-vi"
        let directory = URL(fileURLWithPath: "/tmp/pal-shots").appending(path: label)
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        let date = Date(timeIntervalSince1970: 1_800_000_000)
        let lines = [
            "localizations: \(Bundle.main.localizations.sorted())",
            "preferred: \(Bundle.main.preferredLocalizations)",
            "system languages: \(Locale.preferredLanguages)",
            "locale: \(Locale.current.identifier)",
            "date: \(date.formatted(date: .complete, time: .shortened))",
            "relative: \(Date().addingTimeInterval(-86_400).formatted(.relative(presentation: .named)))",
            "weekdays: \(Calendar.current.shortWeekdaySymbols)",
            "bytes: \(ByteCountFormatter.string(fromByteCount: 1_500_000, countStyle: .file))",
            "list: \(ListFormatter.localizedString(byJoining: ["A", "B", "C"]))",
            "chat timestamp: \(ChatTimestampCache.shared.label(for: date))",
        ]
        #if os(macOS)
        let file = directory.appending(path: "probe-mac.txt")
        #else
        let file = directory.appending(path: "probe-iphone.txt")
        #endif
        try (lines.joined(separator: "\n") + "\n").write(to: file, atomically: true, encoding: .utf8)
    }
}
