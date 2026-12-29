import Foundation
import PalChat
import PalProtocol

enum SecureFormWording {
    static func kindLabel(_ kind: SecureFormKind, bot: String) -> String {
        switch kind {
        case .secret: String(localized: "Secret request")
        case .credential: String(localized: "Sign-in request · \(bot)'s computer")
        case .takeover: String(localized: "Take-over request · \(bot)'s computer")
        case .connector: String(localized: "Connector offer · from your Connectors list")
        case .permission: String(localized: "Permission to use an app", table: "PermissionAccess")
        }
    }

    static func icon(_ kind: SecureFormKind) -> String {
        switch kind {
        case .secret: "key"
        case .credential: "laptopcomputer"
        case .takeover: "hand.raised"
        case .connector: "puzzlepiece.extension"
        case .permission: "checkmark.shield"
        }
    }

    static func submitTitle(_ kind: SecureFormKind) -> String {
        switch kind {
        case .secret: String(localized: "Save")
        case .credential: String(localized: "Sign in")
        case .takeover: String(localized: "Hand back")
        case .connector: String(localized: "Connect")
        case .permission: PermissionCardWording.allow
        }
    }

    static func serviceName(_ request: SecureFormRequest) -> String {
        request.serviceName ?? request.service ?? request.title
    }

    static func connectorTitle(_ request: SecureFormRequest) -> String {
        String(localized: "Connect \(serviceName(request))")
    }

    static func connectorFieldsPurpose(_ request: SecureFormRequest) -> String {
        let name = serviceName(request)
        return request.fields.count == 1
            ? String(localized: "One thing \(name) needs from you.")
            : String(localized: "A few things \(name) needs from you.")
    }

    static func permissionNotice(_ phase: SecureFormPhase, bot: String, app: String) -> String? {
        switch phase {
        case .allowed: String(localized: "\(bot) can use \(app)", table: "PermissionAccess")
        case .denied: String(localized: "You denied \(app)", table: "PermissionAccess")
        case .resolvedElsewhere: String(localized: "Already answered on another device.", table: "PermissionAccess")
        default: terminalNotice(phase, bot: bot)
        }
    }

    static func terminalNotice(_ phase: SecureFormPhase, bot: String) -> String? {
        switch phase {
        case .submitted: String(localized: "Sent securely.")
        case .cancelled: String(localized: "Cancelled")
        case .expired: String(localized: "This request has expired. Ask \(bot) to try again.")
        case .resolvedElsewhere: String(localized: "Already answered on another device.")
        case .editing, .sending, .error, .allowed, .denied: nil
        }
    }

    static func elapsed(_ seconds: TimeInterval) -> String {
        let total = Int(seconds)
        let rest = total % 60
        return "\(total / 60):\(rest < 10 ? "0" : "")\(rest)"
    }

    static func recordTitle(_ record: SecureFormRecord, bot: String) -> String {
        let name = record.subject
        return switch (record.outcome, record.kind) {
        case (.allowed, _), (.submitted, .permission): String(localized: "\(bot) can use \(name)", table: "PermissionAccess")
        case (.denied, _): String(localized: "You denied \(name)", table: "PermissionAccess")
        case (.submitted, .secret): String(localized: "Saved securely")
        case (.submitted, .credential): String(localized: "Sign-in details provided")
        case (.submitted, .takeover): String(localized: "Handed back")
        case (.submitted, .connector): String(localized: "Connected \(name)")
        case (.cancelled, .connector): String(localized: "You chose not now")
        case (.cancelled, _): String(localized: "You cancelled this request")
        case (.expired, .connector): String(localized: "This offer has expired")
        case (.expired, _): String(localized: "This request has expired")
        }
    }

    static func recordSubtitle(_ record: SecureFormRecord, bot: String) -> String {
        let name = record.subject
        return switch (record.outcome, record.kind) {
        case (.allowed, _): ""
        case (.denied, _): String(localized: "\(bot) can’t use \(name) yet.", table: "PermissionAccess")
        case (.submitted, _): record.site ?? record.title
        case (.cancelled, .connector): String(localized: "\(name) was not connected. Ask \(bot) again any time.")
        case (.cancelled, _): String(localized: "Nothing was sent. Ask \(bot) to try again.")
        case (.expired, .connector): String(localized: "\(bot) moved on. Nothing was connected.")
        case (.expired, _): String(localized: "\(bot) stopped waiting. Nothing was sent. Ask \(bot) to try again.")
        }
    }

    static func recordIcon(_ outcome: SecureFormCard.Outcome) -> String {
        switch outcome {
        case .submitted: "checkmark.shield"
        case .cancelled: "xmark.circle"
        case .expired: "clock"
        case .allowed: "checkmark.shield"
        case .denied: "xmark.circle"
        }
    }
}
