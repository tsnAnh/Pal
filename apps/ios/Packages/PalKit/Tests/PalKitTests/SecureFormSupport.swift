import Foundation
import PalProtocol

enum SecureFormFixture {
    static let sessionID = "s1"
    static let expiry: Double = 1_900_000_000

    static func requestPayload(
        promptID: String = "f1",
        kind: String = "secret",
        title: String = "Juno needs your Resend API key",
        fields: [JSONValue]? = nil,
        extra: [String: JSONValue] = [:]
    ) -> JSONValue {
        var object: [String: JSONValue] = [
            "kind": "form",
            "prompt_id": .string(promptID),
            "execution_generation": 1,
            "form_kind": .string(kind),
            "title": .string(title),
            "fields": .array(fields ?? [apiKeyField]),
            "expires_at": .double(expiry),
            "timeout_s": 1800,
        ]
        for (key, value) in extra { object[key] = value }
        return .object(object)
    }

    static let apiKeyField: JSONValue = [
        "id": "key", "label": "Resend API key", "secret": true, "optional": false, "placeholder": "re_…", "help": "Starts with re_.",
    ]

    static let emailField: JSONValue = ["id": "email", "label": "Email or username", "secret": false, "optional": false]
    static let passwordField: JSONValue = ["id": "pw", "label": "Password", "secret": true, "optional": false]
    static let recoveryField: JSONValue = ["id": "code", "label": "Recovery code", "secret": true, "optional": true]

    static func request(
        kind: SecureFormKind = .secret,
        fields: [SecureFormField] = [SecureFormField(id: "key", label: "Resend API key", secret: true)],
        expiresAt: Date? = Date(timeIntervalSince1970: expiry),
        steps: [String] = [],
        serviceName: String? = nil
    ) -> SecureFormRequest {
        SecureFormRequest(
            kind: kind,
            title: "Juno needs something",
            steps: steps,
            serviceName: serviceName,
            fields: fields,
            expiresAt: expiresAt
        )
    }
}

func keySet(_ value: JSONValue?) -> Set<String> {
    Set((value?.objectValue ?? [:]).keys)
}
