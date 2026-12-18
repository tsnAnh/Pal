import Foundation

public extension AdmissionStatus {
    var mentionOutcomes: [MentionOutcome] { mentions ?? [] }
}

public struct MentionOutcome: Codable, Sendable, Hashable {
    public enum Status: String, Codable, Sendable, Hashable {
        case delivered
        case offline
        case failed

        public init(from decoder: any Decoder) throws {
            let raw = try decoder.singleValueContainer().decode(String.self)
            self = Status(rawValue: raw) ?? .failed
        }
    }

    public var botID: String
    public var status: Status

    public init(botID: String, status: Status) {
        self.botID = botID
        self.status = status
    }

    enum CodingKeys: String, CodingKey {
        case botID = "bot"
        case status
    }
}
