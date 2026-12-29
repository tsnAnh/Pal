import Foundation

enum DateSentence {
    static func nextRun(_ when: String, bundle: Bundle = .main) -> String {
        String(localized: "Next run \(when)", table: "DateWords", bundle: bundle)
    }

    static func runningSince(_ when: String, bundle: Bundle = .main) -> String {
        String(localized: "Running since \(when)", table: "DateWords", bundle: bundle)
    }

    static func restarted(runningSince when: String, bundle: Bundle = .main) -> String {
        String(localized: "Pal restarted. Running since \(when).", table: "DateWords", bundle: bundle)
    }

    static func certificate(validUntil when: String, bundle: Bundle = .main) -> String {
        String(localized: "Certificate valid until \(when)", table: "DateWords", bundle: bundle)
    }

    static func started(_ when: String, bundle: Bundle = .main) -> String {
        String(localized: "Started \(when)", table: "DateWords", bundle: bundle)
    }

    static func last(_ when: String, bundle: Bundle = .main) -> String {
        String(localized: "last \(when)", table: "DateWords", bundle: bundle)
    }

    static func expired(_ when: String, bundle: Bundle = .main) -> String {
        String(localized: "Expired \(when)", table: "DateWords", bundle: bundle)
    }

    static func reportWindow(bundle: Bundle = .main) -> String {
        String(localized: "Pal keeps the last two minutes of what happened.", table: "DateWords", bundle: bundle)
    }

    static func createdLabel(bundle: Bundle = .main) -> String {
        String(localized: "Created", table: "DateWords", bundle: bundle)
    }

    static func startedLabel(bundle: Bundle = .main) -> String {
        String(localized: "Started", table: "DateWords", bundle: bundle)
    }

    static func completedLabel(bundle: Bundle = .main) -> String {
        String(localized: "Completed", table: "DateWords", bundle: bundle)
    }

    static func statusLabel(bundle: Bundle = .main) -> String {
        String(localized: "Status", table: "DateWords", bundle: bundle)
    }

    static func uptimeLabel(bundle: Bundle = .main) -> String {
        String(localized: "Computer uptime", table: "DateWords", bundle: bundle)
    }

    static func unknownUptime(bundle: Bundle = .main) -> String {
        String(localized: "Unknown", table: "DateWords", bundle: bundle)
    }

    static func didNotReturn(seconds: Int, lastError: String?, bundle: Bundle = .main) -> String {
        guard let lastError else { return String(localized: "Pal did not come back after \(seconds) seconds.", table: "DateWords", bundle: bundle) }
        return String(localized: "Pal did not come back after \(seconds) seconds. Last error: \(lastError).", table: "DateWords", bundle: bundle)
    }
}
