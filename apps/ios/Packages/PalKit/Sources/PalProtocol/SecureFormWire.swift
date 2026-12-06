import Foundation

public enum SecureFormKind: String, Codable, Sendable, Hashable, CaseIterable {
    case secret
    case credential
    case takeover
    case connector
}

public struct SecureFormField: Codable, Sendable, Hashable, Identifiable {
    public var id: String
    public var label: String
    public var secret: Bool
    public var optional: Bool
    public var help: String?
    public var placeholder: String?

    public init(
        id: String,
        label: String,
        secret: Bool,
        optional: Bool = false,
        help: String? = nil,
        placeholder: String? = nil
    ) {
        self.id = id
        self.label = label
        self.secret = secret
        self.optional = optional
        self.help = help
        self.placeholder = placeholder
    }

    public init(from decoder: any Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        id = try container.decode(String.self, forKey: .id)
        label = try container.decode(String.self, forKey: .label)
        secret = try container.decodeIfPresent(Bool.self, forKey: .secret) ?? false
        optional = try container.decodeIfPresent(Bool.self, forKey: .optional) ?? false
        help = try container.decodeIfPresent(String.self, forKey: .help).flatMap { $0.isEmpty ? nil : $0 }
        placeholder = try container.decodeIfPresent(String.self, forKey: .placeholder).flatMap { $0.isEmpty ? nil : $0 }
    }

    enum CodingKeys: String, CodingKey {
        case id
        case label
        case secret
        case optional
        case help
        case placeholder
    }
}

public struct SecureFormRequest: Decodable, Sendable, Hashable {
    public static let defaultTimeoutSeconds = 1800

    public var kind: SecureFormKind
    public var title: String
    public var purpose: String?
    public var site: String?
    public var steps: [String]
    public var service: String?
    public var serviceName: String?
    public var fields: [SecureFormField]
    public var expiresAt: Date?
    public var timeoutSeconds: Int

    public init(
        kind: SecureFormKind,
        title: String,
        purpose: String? = nil,
        site: String? = nil,
        steps: [String] = [],
        service: String? = nil,
        serviceName: String? = nil,
        fields: [SecureFormField] = [],
        expiresAt: Date? = nil,
        timeoutSeconds: Int = SecureFormRequest.defaultTimeoutSeconds
    ) {
        self.kind = kind
        self.title = title
        self.purpose = purpose
        self.site = site
        self.steps = steps
        self.service = service
        self.serviceName = serviceName
        self.fields = fields
        self.expiresAt = expiresAt
        self.timeoutSeconds = timeoutSeconds
    }

    public init(from decoder: any Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        kind = try container.decode(SecureFormKind.self, forKey: .kind)
        title = try container.decode(String.self, forKey: .title)
        purpose = try container.decodeIfPresent(String.self, forKey: .purpose).flatMap { $0.isEmpty ? nil : $0 }
        site = try container.decodeIfPresent(String.self, forKey: .site).flatMap { $0.isEmpty ? nil : $0 }
        steps = try container.decodeIfPresent([String].self, forKey: .steps) ?? []
        service = try container.decodeIfPresent(String.self, forKey: .service).flatMap { $0.isEmpty ? nil : $0 }
        serviceName = try container.decodeIfPresent(String.self, forKey: .serviceName).flatMap { $0.isEmpty ? nil : $0 }
        fields = try container.decodeIfPresent([SecureFormField].self, forKey: .fields) ?? []
        expiresAt = try container.decodeIfPresent(Double.self, forKey: .expiresAt).map { Date(timeIntervalSince1970: $0) }
        timeoutSeconds = try container.decodeIfPresent(Int.self, forKey: .timeoutSeconds) ?? Self.defaultTimeoutSeconds
    }

    enum CodingKeys: String, CodingKey {
        case kind = "form_kind"
        case title
        case purpose
        case site
        case steps
        case service
        case serviceName = "service_name"
        case fields
        case expiresAt = "expires_at"
        case timeoutSeconds = "timeout_s"
    }
}

public enum SecureFormStatus: String, Codable, Sendable, Hashable {
    case submitted
    case cancelled
    case expired
}

public struct SecureFormSettled: Decodable, Sendable, Hashable {
    public var promptID: String
    public var status: SecureFormStatus

    public init(promptID: String, status: SecureFormStatus) {
        self.promptID = promptID
        self.status = status
    }

    enum CodingKeys: String, CodingKey {
        case promptID = "prompt_id"
        case status
    }
}

public enum SecureFormSubmitStatus: String, Sendable, Hashable {
    case submitted
    case expired
    case alreadyResolved = "already_resolved"
    case failed

    public init(wire raw: String?) {
        self = raw.flatMap(Self.init(rawValue:)) ?? .failed
    }
}

public enum SecureFormCancelStatus: String, Sendable, Hashable {
    case cancelled
    case expired
    case alreadyResolved = "already_resolved"
    case failed

    public init(wire raw: String?) {
        self = raw.flatMap(Self.init(rawValue:)) ?? .failed
    }
}

public enum SecureFormWire {
    public static let capability = "secure-form-v1"
    public static let submitMethod = "form.submit"
    public static let cancelMethod = "form.cancel"
    public static let requestEvent = "form.request"
    public static let settledEvent = "form.settled"

    public static func submitParams(
        sessionID: String,
        executionGeneration: Int,
        promptID: String,
        values: [String: SecretString]
    ) -> JSONValue {
        var revealed: [String: JSONValue] = [:]
        for (fieldID, value) in values { revealed[fieldID] = .string(value.reveal()) }
        return [
            "session_id": .string(sessionID),
            "execution_generation": .int(executionGeneration),
            "prompt_id": .string(promptID),
            "values": .object(revealed),
        ]
    }

    public static func cancelParams(sessionID: String, executionGeneration: Int, promptID: String) -> JSONValue {
        [
            "session_id": .string(sessionID),
            "execution_generation": .int(executionGeneration),
            "prompt_id": .string(promptID),
        ]
    }

    public static func submitStatus(_ result: JSONValue) -> SecureFormSubmitStatus {
        SecureFormSubmitStatus(wire: result["status"]?.stringValue)
    }

    public static func cancelStatus(_ result: JSONValue) -> SecureFormCancelStatus {
        SecureFormCancelStatus(wire: result["status"]?.stringValue)
    }
}

extension SessionEvent {
    static func formEvent(type: String, value: JSONValue) -> SessionEvent? {
        switch type {
        case SecureFormWire.requestEvent:
            guard let prompt = try? value.decoded(as: PendingPrompt.self), prompt.kind == .form else { return nil }
            return .formRequest(prompt)
        case SecureFormWire.settledEvent:
            return (try? value.decoded(as: SecureFormSettled.self)).map(SessionEvent.formSettled)
        default:
            return nil
        }
    }
}
