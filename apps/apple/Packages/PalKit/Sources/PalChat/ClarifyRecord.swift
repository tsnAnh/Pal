import Foundation

public struct ClarifyRecord: Sendable, Hashable {
    public enum Answer: Sendable, Hashable {
        case answered([String])
        case skipped
        case closed
    }

    public var question: String
    public var answer: Answer
    public var choices: [String]
    public var multiSelect: Bool

    public init(question: String, answer: Answer, choices: [String] = [], multiSelect: Bool = false) {
        self.question = question
        self.answer = answer
        self.choices = choices
        self.multiSelect = multiSelect
    }

    public static func callID(ofItemID id: String) -> String? {
        let prefix = "tool:"
        guard id.hasPrefix(prefix), let hash = id.lastIndex(of: "#") else { return nil }
        return String(id[id.index(id.startIndex, offsetBy: prefix.count)..<hash])
    }

    var summaryText: String {
        switch answer {
        case .answered(let picks): "\(question) -> \(picks.joined(separator: ", "))"
        case .skipped: "\(question) -> skipped"
        case .closed: question
        }
    }
}

struct ClarifyResult: Decodable {
    struct Response: Decodable {
        enum Status: String, Decodable {
            case answered
            case skipped
            case unanswered
        }

        let question: String
        let status: Status
        let userResponse: [String]?
        let choices: [String]
        let answeredAsList: Bool

        enum CodingKeys: String, CodingKey {
            case question
            case status
            case userResponse = "user_response"
            case choices = "choices_offered"
        }

        init(from decoder: any Decoder) throws {
            let container = try decoder.container(keyedBy: CodingKeys.self)
            question = try container.decode(String.self, forKey: .question)
            status = try container.decode(Status.self, forKey: .status)
            if let many = try? container.decodeIfPresent([String].self, forKey: .userResponse) {
                userResponse = many
                answeredAsList = true
            } else if let one = try? container.decodeIfPresent(String.self, forKey: .userResponse) {
                userResponse = [one]
                answeredAsList = false
            } else {
                userResponse = nil
                answeredAsList = false
            }
            choices = ((try? container.decodeIfPresent([String].self, forKey: .choices)) ?? nil) ?? []
        }

        var record: ClarifyRecord {
            let picks = (userResponse ?? []).filter { !$0.isEmpty }
            guard status == .answered, !picks.isEmpty else {
                return ClarifyRecord(question: question, answer: .skipped, choices: choices)
            }
            return ClarifyRecord(question: question, answer: .answered(picks), choices: choices, multiSelect: answeredAsList)
        }
    }

    enum Outcome: String {
        case queued
    }

    let responses: [Response]
    let outcome: String?

    init?(json: String?) {
        guard let data = json?.data(using: .utf8),
              let decoded = try? JSONDecoder().decode(ClarifyResult.self, from: data),
              !decoded.responses.isEmpty
        else { return nil }
        self = decoded
    }

    var records: [ClarifyRecord] {
        let waiting = outcome == Outcome.queued.rawValue
        return responses.filter { !waiting || $0.status != .unanswered }.map(\.record)
    }
}
