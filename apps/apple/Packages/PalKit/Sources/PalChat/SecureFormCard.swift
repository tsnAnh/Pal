import Foundation
import PalProtocol

public struct SecureFormCard: Sendable, Hashable {
    public enum Outcome: Sendable, Hashable {
        case submitted
        case cancelled
        case expired
        case allowed
        case denied

        init(_ status: SecureFormStatus) {
            switch status {
            case .submitted: self = .submitted
            case .cancelled: self = .cancelled
            case .expired: self = .expired
            case .allowed: self = .allowed
            case .denied: self = .denied
            }
        }
    }

    public var promptID: String
    public var executionGeneration: Int
    public var request: SecureFormRequest
    public var outcome: Outcome?
    public var settledAt: Date?
    public var providedFieldIDs: Set<String>?

    public init(promptID: String, executionGeneration: Int, request: SecureFormRequest) {
        self.promptID = promptID
        self.executionGeneration = executionGeneration
        self.request = request
    }

    public var isPending: Bool { outcome == nil }

    mutating func settle(_ status: SecureFormStatus, at date: Date) {
        outcome = Outcome(status)
        settledAt = date
    }

    public var record: SecureFormRecord? {
        guard let outcome else { return nil }
        let sent = outcome == .submitted
        let entries = request.fields.map { field in
            SecureFormRecord.Entry(
                label: field.label,
                provided: sent && (providedFieldIDs?.contains(field.id) ?? !field.optional)
            )
        }
        let time = outcome == .expired ? (request.expiresAt ?? settledAt) : settledAt
        return SecureFormRecord(
            kind: request.kind,
            title: request.title,
            subject: request.serviceName ?? request.service ?? request.title,
            site: request.site,
            service: request.service,
            outcome: outcome,
            entries: entries,
            time: time
        )
    }
}

public struct SecureFormRecord: Sendable, Hashable {
    public struct Entry: Sendable, Hashable {
        public var label: String
        public var provided: Bool
    }

    public var kind: SecureFormKind
    public var title: String
    public var subject: String
    public var site: String?
    public var service: String?
    public var outcome: SecureFormCard.Outcome
    public var entries: [Entry]
    public var time: Date?
}

extension TranscriptItem {
    var secureFormCard: SecureFormCard? {
        if case .secureForm(let card) = content { card } else { nil }
    }
}
