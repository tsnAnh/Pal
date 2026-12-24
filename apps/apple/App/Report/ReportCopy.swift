import Foundation
import PalReport

enum ReportCopy {
    struct Failure: Equatable {
        let lead: String
        let rest: String

        var sentence: String { lead + rest }
        var isServerRefusal: Bool { !rest.isEmpty }
    }

    static var formTitle: String { String(localized: "Report a problem") }
    static var sentencePlaceholder: String { String(localized: "What went wrong, in one sentence") }
    static var screenshotTitle: String { String(localized: "Screenshot") }
    static var chatTitle: String { String(localized: "Chat content") }
    static var previewTitle: String { String(localized: "What will be sent") }
    static var previewLink: String { String(localized: "See what will be sent") }
    static var offlineNote: String {
        String(localized: "You are offline. The report is saved on this device and will send itself when you are back online.")
    }

    static func screenshotCaption(chatShown: Bool) -> String {
        chatShown ? String(localized: "Chat text shown") : String(localized: "Chat text covered")
    }

    static func chatCaption(chatShown: Bool) -> String {
        chatShown ? String(localized: "Sends the chat text with the report") : String(localized: "Sends only the length, not the text")
    }

    static func trackTitle(number: Int?) -> String {
        number.map { String(localized: "Report #\($0)") } ?? String(localized: "Report")
    }

    static func title(_ step: ReportProgress.Step) -> String {
        switch step {
        case .received: String(localized: "Received")
        case .reproduced: String(localized: "Reproduced")
        case .fixing: String(localized: "Fixing")
        case .newBuildOnDevice: String(localized: "New build on this device")
        }
    }

    static func detail(_ line: ReportProgress.Line, zone: TimeZone = .current, locale: Locale = .current) -> String? {
        guard line.status != .pending else { return nil }
        let time = line.at.map { time($0, zone: zone, locale: locale) }
        if line.step == .fixing, let time { return String(localized: "Started \(time)") }
        let note = line.note.map { $0.prefix(1).lowercased() + $0.dropFirst() }
        let parts = [time, note].compactMap { $0 }
        return parts.isEmpty ? nil : parts.joined(separator: ", ")
    }

    static func time(_ date: Date, zone: TimeZone = .current, locale: Locale = .current) -> String {
        var style = Date.FormatStyle(locale: locale, timeZone: zone)
        style = style.hour(.twoDigits(amPM: .omitted)).minute(.twoDigits)
        return date.formatted(style)
    }

    static func failure(_ reason: String) -> Failure {
        switch reason {
        case "too_many_unsent": Failure(lead: String(localized: "Too many reports are waiting to send. Wait for some to go through first."), rest: "")
        case "storage": Failure(lead: String(localized: "Pal could not save the report on this device."), rest: "")
        case "build": Failure(lead: String(localized: "Pal could not prepare the report."), rest: "")
        case "signed_out": Failure(lead: String(localized: "You are signed out. Sign in to send the report."), rest: "")
        default:
            Failure(
                lead: String(localized: "Your server did not accept the report."),
                rest: " " + String(localized: "The report is still on this device.")
            )
        }
    }
}
