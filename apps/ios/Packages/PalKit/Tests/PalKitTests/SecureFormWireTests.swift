import Foundation
import PalProtocol
import Testing

@Suite("Secure form wire")
struct SecureFormWireTests {
    private let canary = "CANARY-secret-value-7f3a"

    @Test func methodNamesAndCapabilityMatchTheGateway() {
        #expect(SecureFormWire.submitMethod == "form.submit")
        #expect(SecureFormWire.cancelMethod == "form.cancel")
        #expect(SecureFormWire.requestEvent == "form.request")
        #expect(SecureFormWire.settledEvent == "form.settled")
        #expect(SecureFormWire.capability == "secure-form-v1")
    }

    @Test func submitParamsCarryExactlyTheFourKeys() {
        let params = SecureFormWire.submitParams(
            sessionID: "s1", executionGeneration: 3, promptID: "f1",
            values: ["email": SecretString("ada@example.com"), "pw": SecretString(canary)]
        )
        #expect(keySet(params) == ["session_id", "execution_generation", "prompt_id", "values"])
        #expect(params["session_id"]?.stringValue == "s1")
        #expect(params["execution_generation"]?.intValue == 3)
        #expect(params["prompt_id"]?.stringValue == "f1")
        #expect(params["values"]?["pw"]?.stringValue == canary)
        #expect(keySet(params["values"]) == ["email", "pw"])
    }

    @Test func aTakeoverHandBackSendsEmptyValues() {
        let params = SecureFormWire.submitParams(sessionID: "s1", executionGeneration: 1, promptID: "f1", values: [:])
        #expect(params["values"]?.objectValue?.isEmpty == true)
    }

    @Test func cancelParamsCarryExactlyTheThreeKeys() {
        let params = SecureFormWire.cancelParams(sessionID: "s1", executionGeneration: 2, promptID: "f1")
        #expect(keySet(params) == ["session_id", "execution_generation", "prompt_id"])
    }

    @Test func resultStatusesDecodeAndUnknownMeansFailed() {
        for status in ["submitted", "expired", "already_resolved", "failed"] {
            #expect(SecureFormWire.submitStatus(["status": .string(status)]).rawValue == status)
        }
        #expect(SecureFormWire.submitStatus(["status": "weird"]) == .failed)
        #expect(SecureFormWire.submitStatus([:]) == .failed)
        #expect(SecureFormWire.submitStatus(["status": "submitted", "handles": ["key": "v1"]]) == .submitted)
        for status in ["cancelled", "expired", "already_resolved"] {
            #expect(SecureFormWire.cancelStatus(["status": .string(status)]).rawValue == status)
        }
    }

    @Test func formRequestDecodesEveryField() throws {
        let payload = SecureFormFixture.requestPayload(
            kind: "credential",
            fields: [SecureFormFixture.emailField, SecureFormFixture.passwordField, SecureFormFixture.recoveryField],
            extra: ["site": "billing.example.com", "purpose": "Sign in", "service": "github", "service_name": "GitHub", "steps": ["Open it."]]
        )
        guard case .formRequest(let prompt) = SessionEvent(type: "form.request", payload: payload) else {
            Issue.record("not a form request")
            return
        }
        #expect(prompt.kind == .form && prompt.promptID == "f1" && prompt.executionGeneration == 1)
        let form = try #require(prompt.secureForm)
        #expect(form.kind == .credential)
        #expect(form.title == "Juno needs your Resend API key")
        #expect(form.site == "billing.example.com" && form.purpose == "Sign in")
        #expect(form.service == "github" && form.serviceName == "GitHub" && form.steps == ["Open it."])
        #expect(form.fields.map(\.id) == ["email", "pw", "code"])
        #expect(form.fields.map(\.secret) == [false, true, true])
        #expect(form.fields.map(\.optional) == [false, false, true])
        #expect(form.expiresAt == Date(timeIntervalSince1970: SecureFormFixture.expiry))
        #expect(form.timeoutSeconds == 1800)
    }

    @Test func fieldHelpAndPlaceholderSurvive() throws {
        let prompt = try SecureFormFixture.requestPayload().decoded(as: PendingPrompt.self)
        let field = try #require(prompt.secureForm?.fields.first)
        #expect(field.help == "Starts with re_." && field.placeholder == "re_…")
    }

    @Test func anUnknownFormKindDoesNotBreakTheRestOfThePromptList() throws {
        let snapshot: JSONValue = [
            "session_id": "s1", "messages": [], "replay_epoch": "e1", "last_sequence": 0,
            "prompts": [
                SecureFormFixture.requestPayload(promptID: "bad", kind: "teleport"),
                ["kind": "clarify", "prompt_id": "p1", "execution_generation": 1, "question": "Which?"],
                SecureFormFixture.requestPayload(promptID: "f2"),
            ],
        ]
        let decoded = try snapshot.decoded(as: SessionSnapshot.self)
        #expect(decoded.prompts.map(\.promptID) == ["bad", "p1", "f2"])
        #expect(decoded.prompts.map { $0.secureForm != nil } == [false, false, true])
        guard case .formRequest(let unknown) = SessionEvent(type: "form.request", payload: SecureFormFixture.requestPayload(kind: "teleport")) else {
            Issue.record("not a form request")
            return
        }
        #expect(unknown.secureForm == nil)
    }

    @Test func replayedFormPromptsDecodeFromSessionResume() throws {
        let snapshot: JSONValue = [
            "session_id": "s1", "messages": [], "replay_epoch": "e1", "last_sequence": 0,
            "prompts": [SecureFormFixture.requestPayload()],
        ]
        let decoded = try snapshot.decoded(as: SessionSnapshot.self)
        #expect(decoded.prompts.first?.kind == .form)
        #expect(decoded.prompts.first?.secureForm?.fields.count == 1)
    }

    @Test func formSettledDecodesEveryStatus() {
        for status in ["submitted", "cancelled", "expired"] {
            let event = SessionEvent(type: "form.settled", payload: ["prompt_id": "f1", "execution_generation": 1, "status": .string(status)])
            guard case .formSettled(let settled) = event else {
                Issue.record("not a settled event for \(status)")
                continue
            }
            #expect(settled.promptID == "f1" && settled.status.rawValue == status)
        }
        let bogus: JSONValue = ["prompt_id": "f1", "status": "bogus"]
        #expect(SessionEvent(type: "form.settled", payload: bogus) == .unknown(type: "form.settled", payload: bogus))
    }

    @Test func aSecretStringNeverPrintsItsValue() {
        let secret = SecretString(canary)
        var dumped = ""
        dump(secret, to: &dumped)
        let renderings = [
            secret.description, secret.debugDescription, String(describing: secret), String(reflecting: secret),
            "\(secret)", dumped, "\(["pw": secret])",
        ]
        for text in renderings { #expect(!text.contains(canary)) }
        let submission = SecureFormWire.submitParams(sessionID: "s1", executionGeneration: 1, promptID: "f1", values: ["pw": secret])
        #expect(submission["values"]?["pw"]?.stringValue == canary)
    }
}
