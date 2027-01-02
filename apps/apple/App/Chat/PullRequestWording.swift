import Foundation
import PalBotProfile
import PalProtocol

enum PullRequestWording {
    static func sentence(_ standing: PullRequestStanding) -> String {
        switch standing {
        case .failed(let count): String(localized: "\(count) checks failed", table: table)
        case .unknown: String(localized: "Check results unknown", table: table)
        case .hidden: String(localized: "You can't see these checks", table: table)
        case .revoked: String(localized: "No access anymore", table: table)
        case .passed(let done, let total): String(localized: "\(done)/\(total) checks passed, waiting for you", table: table)
        case .noChecks: String(localized: "No checks, waiting for you", table: table)
        case .running(let done, let total): String(localized: "Checking, \(done) of \(total) done", table: table)
        case .draft: String(localized: "Draft, not checked yet", table: table)
        case .merged, .closed: ended(standing)
        }
    }

    private static func ended(_ standing: PullRequestStanding) -> String {
        guard case .merged(let date) = standing else { return String(localized: "Closed without merging", table: table) }
        guard let date else { return String(localized: "Merged", table: table) }
        let day = date.formatted(.dateTime.day().month())
        return String(localized: "Merged \(day)", table: table)
    }

    static func group(_ group: PullRequestGroup, count: Int) -> String {
        let name = switch group {
        case .needsYou: String(localized: "Needs you", table: table)
        case .running: String(localized: "Running", table: table)
        case .done: String(localized: "Done", table: table)
        }
        return "\(name) · \(count)"
    }

    static func intro(needsYou count: Int) -> String {
        count == 0
            ? String(localized: "No pull requests need you.", table: table)
            : String(localized: "\(count) pull requests need you.", table: table)
    }

    static func number(_ number: Int?) -> String {
        number.map { "#\($0)" } ?? ""
    }

    static func checks(_ summary: PullRequestCheckSummary) -> String {
        switch summary {
        case .unknown: String(localized: "Unknown (not counted as passed)", table: table)
        case .hidden: String(localized: "You can't see this run", table: table)
        case .noRuns: String(localized: "No checks have run", table: table)
        case .running(let done, let total): String(localized: "\(done) of \(total) checks done", table: table)
        case .failed(let failed, let total): String(localized: "\(failed) of \(total) checks failed", table: table)
        case .passed(let total): String(localized: "All \(total) checks passed", table: table)
        }
    }

    static var detailTitle: String { String(localized: "Pull request", table: "PullRequestStatus") }

    static func state(_ details: PullRequestDetails) -> String {
        switch details.state {
        case .open: String(localized: "Open", table: table)
        case .draft: String(localized: "Draft", table: table)
        case .merged: mergedState(into: details.baseBranch, at: details.mergedAt)
        case .closed: closedState(at: details.closedAt)
        case .unknown: String(localized: "Unknown", table: table)
        }
    }

    private static func mergedState(into branch: String?, at date: Date?) -> String {
        guard let branch, let date else { return String(localized: "Merged", table: table) }
        let time = moment(date)
        return String(localized: "Merged into \(branch) at \(time)", table: table)
    }

    private static func closedState(at date: Date?) -> String {
        guard let date else { return String(localized: "Closed without merging", table: table) }
        let time = moment(date)
        return String(localized: "Closed at \(time), not merged", table: table)
    }

    private static func moment(_ date: Date) -> String {
        date.formatted(.dateTime.day().month().hour().minute())
    }

    static func changes(_ details: PullRequestDetails) -> String? {
        guard let additions = details.additions, let deletions = details.deletions, let files = details.changedFiles else { return nil }
        return String(localized: "+\(additions) added, −\(deletions) removed, \(files) files", table: table)
    }

    static func live(_ isLive: Bool, updatedAt: Date?) -> String {
        guard let updatedAt else {
            return isLive
                ? String(localized: "Live updates", table: table)
                : String(localized: "Live updates stopped", table: table)
        }
        let time = clock(updatedAt)
        return isLive
            ? String(localized: "Live updates · last \(time)", table: table)
            : String(localized: "Live updates stopped · last \(time)", table: table)
    }

    static func stale(updatedAt: Date?) -> String {
        guard let updatedAt else { return String(localized: "Live updates stopped.", table: table) }
        let time = clock(updatedAt)
        return String(localized: "Live updates stopped. Showing status from \(time).", table: table)
    }

    private static func clock(_ date: Date) -> String {
        date.formatted(date: .omitted, time: .shortened)
    }

    private static let table = "PullRequestStatus"
}
