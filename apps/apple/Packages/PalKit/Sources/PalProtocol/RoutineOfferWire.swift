import Foundation

public enum RoutineOfferStatus: String, Codable, Sendable, Hashable {
    case pending
    case accepted
    case dismissed
    case expired
    case unknown

    public init(from decoder: any Decoder) throws {
        self = Self(rawValue: try decoder.singleValueContainer().decode(String.self)) ?? .unknown
    }
}

public enum RoutineOfferRefusal: String, Codable, Sendable, Hashable {
    case notFound = "not_found"
    case alreadyAccepted = "already_accepted"
    case alreadyDismissed = "already_dismissed"
    case expired
    case invalidJob = "invalid_job"
    case notScheduled = "not_scheduled"
    case busy
    case unavailable
    case unknown

    public init(from decoder: any Decoder) throws {
        self = Self(rawValue: try decoder.singleValueContainer().decode(String.self)) ?? .unknown
    }
}

public enum RoutineOfferWire {
    public static let listMethod = "cron.offers.list"
    public static let acceptMethod = "cron.offers.accept"
    public static let dismissMethod = "cron.offers.dismiss"
    public static let setEnabledMethod = "cron.offers.set_enabled"
    public static let changedEvent = "cron.offers.changed"
    public static let includeSettledParam = "include_settled"
}

public struct RoutineOfferRowWire: Codable, Sendable, Hashable {
    public var id: String
    public var title: String
    public var when: String?
    public var task: String?
    public var sendsTo: String?
    public var status: RoutineOfferStatus
    public var jobID: String?
    public var toolCallID: String?
    public var firstRunAt: String?

    enum CodingKeys: String, CodingKey {
        case id, title, when, task, status
        case sendsTo = "sends_to"
        case jobID = "job_id"
        case toolCallID = "tool_call_id"
        case firstRunAt = "first_run_at"
    }
}

public struct RoutineOfferListWire: Codable, Sendable, Hashable {
    public var offers: [RoutineOfferRowWire]
    public var enabled: Bool?
}

public struct RoutineOfferAnswerWire: Codable, Sendable, Hashable {
    public var ok: Bool
    public var status: RoutineOfferStatus?
    public var jobID: String?
    public var reason: RoutineOfferRefusal?
    public var firstRunAt: String?

    enum CodingKeys: String, CodingKey {
        case ok, status, reason
        case jobID = "job_id"
        case firstRunAt = "first_run_at"
    }
}

public struct RoutineOfferSwitchWire: Codable, Sendable, Hashable {
    public var enabled: Bool
}

public struct RoutineOffersChangedPayload: Codable, Sendable, Hashable {
    public struct Change: Codable, Sendable, Hashable {
        public var id: String
        public var status: RoutineOfferStatus

        public init(id: String, status: RoutineOfferStatus) {
            self.id = id
            self.status = status
        }
    }

    public var profile: String
    public var offers: [Change]

    public init(profile: String, offers: [Change]) {
        self.profile = profile
        self.offers = offers
    }
}
