import Foundation
import PalBotProfile

enum RoutineOfferWording {
    static func place(_ sendsTo: String) -> String {
        switch sendsTo {
        case "This chat": String(localized: "Posts in this chat")
        case "Inbox": String(localized: "Posts in the Inbox")
        default: sendsTo
        }
    }

    static func added(_ offer: RoutineOffer, now: Date = Date(), calendar: Calendar = .current) -> String {
        guard let first = offer.firstRunAt, first > now else { return String(localized: "\(offer.title) added") }
        let time = ClockTime.label(for: first)
        if calendar.isDate(first, inSameDayAs: now) { return String(localized: "\(offer.title) starts today at \(time)") }
        if let tomorrow = calendar.date(byAdding: .day, value: 1, to: now), calendar.isDate(first, inSameDayAs: tomorrow) {
            return String(localized: "\(offer.title) starts tomorrow at \(time)")
        }
        let day = first.formatted(.dateTime.weekday(.abbreviated).month(.abbreviated).day())
        return String(localized: "\(offer.title) starts \(day) at \(time)")
    }

    static func unscheduled(_ title: String) -> String {
        String(localized: "\(title) was added, but it isn't scheduled yet")
    }

    static func declined(_ title: String) -> String {
        String(localized: "\(title) not added")
    }

    static func ended(bot: String) -> String {
        String(localized: "This offer has ended. You can ask \(bot) for it again.")
    }

    static func failure(_ failure: RoutineOfferFailure, bot: String) -> String {
        switch failure {
        case .timePassed: String(localized: "That time has already passed. Ask \(bot) for a new one.")
        case .impossible: String(localized: "This routine can't be added. Ask \(bot) for a new one.")
        case .offline: String(localized: "Couldn't add this. Check your connection and try again.")
        case .busy: String(localized: "Couldn't add this. Try again.")
        case .notDeclined: String(localized: "Couldn't send your answer. Check your connection and try again.")
        }
    }
}
