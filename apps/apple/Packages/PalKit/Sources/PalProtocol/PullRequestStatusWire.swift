import Foundation

public enum PullRequestWireAccess: String, Codable, Sendable, Hashable {
    case granted
    case revoked

    public init(from decoder: any Decoder) throws {
        self = Self(rawValue: try decoder.singleValueContainer().decode(String.self)) ?? .revoked
    }
}

public enum PullRequestState: String, Codable, Sendable, Hashable {
    case open
    case draft
    case merged
    case closed
    case unknown

    public init(from decoder: any Decoder) throws {
        self = Self(rawValue: try decoder.singleValueContainer().decode(String.self)) ?? .unknown
    }
}

public enum PullRequestCheckAccess: String, Codable, Sendable, Hashable {
    case granted
    case denied

    public init(from decoder: any Decoder) throws {
        self = Self(rawValue: try decoder.singleValueContainer().decode(String.self)) ?? .denied
    }
}

public enum PullRequestCheckResult: String, Codable, Sendable, Hashable {
    case passed
    case failed
    case running
    case skipped
    case neutral
    case unknown

    public init(from decoder: any Decoder) throws {
        self = Self(rawValue: try decoder.singleValueContainer().decode(String.self)) ?? .unknown
    }
}

public enum PullRequestWire {
    public static let listMethod = "pr.status.list"
    public static let changedEvent = "pr.status.changed"
}

public struct PullRequestCheckRunWire: Codable, Sendable, Hashable {
    public var runID: JSONValue?
    public var name: String?
    public var step: String?
    public var result: PullRequestCheckResult?
    public var logRef: String?

    enum CodingKeys: String, CodingKey {
        case name, step, result
        case runID = "run_id"
        case logRef = "log_ref"
    }
}

public struct PullRequestCheckSetWire: Codable, Sendable, Hashable {
    public var repo: String?
    public var headSHA: String?
    public var access: PullRequestCheckAccess?
    public var complete: Bool?
    public var runs: [PullRequestCheckRunWire]?

    enum CodingKeys: String, CodingKey {
        case repo, access, complete, runs
        case headSHA = "head_sha"
    }
}

public struct PullRequestItemWire: Codable, Sendable, Hashable {
    public var url: String
    public var access: PullRequestWireAccess?
    public var repo: String?
    public var number: Int?
    public var title: String?
    public var state: PullRequestState?
    public var author: String?
    public var headBranch: String?
    public var baseBranch: String?
    public var additions: Int?
    public var deletions: Int?
    public var changedFiles: Int?
    public var mergedAt: String?
    public var closedAt: String?
    public var checks: PullRequestCheckSetWire?

    enum CodingKeys: String, CodingKey {
        case url, access, repo, number, title, state, author, additions, deletions, checks
        case headBranch = "head_branch"
        case baseBranch = "base_branch"
        case changedFiles = "changed_files"
        case mergedAt = "merged_at"
        case closedAt = "closed_at"
    }
}

public struct PullRequestListWire: Codable, Sendable, Hashable {
    public var items: [PullRequestItemWire]
    public var fetchedAt: String?
    public var live: Bool?

    enum CodingKeys: String, CodingKey {
        case items, live
        case fetchedAt = "fetched_at"
    }
}

public struct PullRequestStatusChangedPayload: Codable, Sendable, Hashable {
    public var profile: String
    public var sessionID: String

    enum CodingKeys: String, CodingKey {
        case profile
        case sessionID = "session_id"
    }

    public init(profile: String, sessionID: String) {
        self.profile = profile
        self.sessionID = sessionID
    }
}
