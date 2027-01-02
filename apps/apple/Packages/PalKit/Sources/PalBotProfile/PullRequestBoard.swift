import Foundation
import PalProtocol

public enum PullRequestCheckSummary: Sendable, Equatable {
    case unknown
    case hidden
    case failed(failed: Int, total: Int)
    case noRuns
    case running(done: Int, total: Int)
    case passed(total: Int)

    public init(_ checks: PullRequestChecks) {
        switch checks {
        case .unreadable: self = .unknown
        case .denied: self = .hidden
        case .runs(let runs): self = Self.summary(of: runs)
        }
    }

    private static func summary(of runs: [PullRequestCheck]) -> PullRequestCheckSummary {
        let failed = runs.filter { $0.result == .failed }.count
        let running = runs.filter { $0.result == .running }.count
        if runs.contains(where: { $0.result == .unknown }) { return .unknown }
        if failed > 0 { return .failed(failed: failed, total: runs.count) }
        if running > 0 { return .running(done: runs.count - running, total: runs.count) }
        return runs.isEmpty ? .noRuns : .passed(total: runs.count)
    }
}

public enum PullRequestGroup: Sendable, CaseIterable {
    case needsYou
    case running
    case done
}

public enum PullRequestStanding: Sendable, Equatable {
    case failed(Int)
    case unknown
    case hidden
    case revoked
    case passed(done: Int, total: Int)
    case noChecks
    case running(done: Int, total: Int)
    case draft
    case merged(Date?)
    case closed

    public init(_ request: PullRequest) {
        guard let details = request.details else {
            self = .revoked
            return
        }
        switch details.state {
        case .merged: self = .merged(details.mergedAt)
        case .closed: self = .closed
        case .unknown: self = .unknown
        case .open, .draft: self = Self.live(PullRequestCheckSummary(details.checks), isDraft: details.state == .draft)
        }
    }

    private static func live(_ checks: PullRequestCheckSummary, isDraft: Bool) -> PullRequestStanding {
        switch checks {
        case .unknown: .unknown
        case .hidden: .hidden
        case .failed(let failed, _): .failed(failed)
        case .running(let done, let total): isDraft ? .draft : .running(done: done, total: total)
        case .noRuns: isDraft ? .draft : .noChecks
        case .passed(let total): isDraft ? .draft : .passed(done: total, total: total)
        }
    }

    public var group: PullRequestGroup {
        switch self {
        case .failed, .unknown, .hidden, .revoked, .passed, .noChecks: .needsYou
        case .running, .draft: .running
        case .merged, .closed: .done
        }
    }

    public var rank: Int {
        switch self {
        case .failed: 0
        case .unknown: 1
        case .hidden, .revoked: 2
        case .passed, .noChecks: 3
        case .running: 4
        case .draft: 5
        case .merged: 6
        case .closed: 7
        }
    }
}

public struct PullRequestRow: Identifiable, Sendable, Equatable {
    public let request: PullRequest
    public let standing: PullRequestStanding

    public var id: String { request.id }

    public init(_ request: PullRequest) {
        self.request = request
        standing = PullRequestStanding(request)
    }
}

public struct PullRequestBoard: Sendable, Equatable {
    public let rows: [PullRequestRow]

    public init(_ requests: [PullRequest] = []) {
        var seen = Set<String>()
        rows = requests.filter { seen.insert($0.id).inserted }
            .map(PullRequestRow.init)
            .enumerated()
            .sorted { ($0.element.standing.rank, $0.offset) < ($1.element.standing.rank, $1.offset) }
            .map(\.element)
    }

    public var isEmpty: Bool { rows.isEmpty }

    public var needsYouCount: Int { rows(in: .needsYou).count }

    public func rows(in group: PullRequestGroup) -> [PullRequestRow] {
        rows.filter { $0.standing.group == group }
    }

    public func row(_ id: String) -> PullRequestRow? {
        rows.first { $0.id == id }
    }
}

public struct PullRequestMention: Sendable, Equatable {
    public let rowID: String
    public let isFromBot: Bool
    public let linksPullRequest: Bool

    public init(rowID: String, isFromBot: Bool, linksPullRequest: Bool) {
        self.rowID = rowID
        self.isFromBot = isFromBot
        self.linksPullRequest = linksPullRequest
    }
}

public enum PullRequestLinks {
    public static func anchor(in messages: some BidirectionalCollection<PullRequestMention>) -> String? {
        messages.reversed().first(where: { $0.isFromBot && $0.linksPullRequest })?.rowID
    }

    public static func appear(in texts: some Sequence<String>) -> Bool {
        texts.contains { text in
            text.contains("/pull/") && text.range(of: #"https://[^\s/]+/[^\s/]+/[^\s/]+/pull/[0-9]+"#, options: .regularExpression) != nil
        }
    }
}

public enum PullRequestCardContent: Sendable, Equatable {
    case loading
    case failed
    case empty
    case revoked
    case requests(PullRequestBoard)

    public static func resolve(phase: PullRequestStatusPhase, board: PullRequestBoard) -> PullRequestCardContent? {
        switch phase {
        case .idle, .unsupported: nil
        case .loading: .loading
        case .failed: .failed
        case .revoked: .revoked
        case .loaded: board.isEmpty ? .empty : .requests(board)
        }
    }
}
