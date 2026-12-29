import PalProtocol

extension SessionAPI {
    public func submitSecureForm(
        sessionID: String,
        executionGeneration: Int,
        promptID: String,
        values: [String: SecretString]
    ) async throws -> SecureFormSubmitStatus {
        let params = SecureFormWire.submitParams(
            sessionID: sessionID,
            executionGeneration: executionGeneration,
            promptID: promptID,
            values: values
        )
        let result = try await call(SecureFormWire.submitMethod, params.objectValue ?? [:])
        return SecureFormWire.submitStatus(result)
    }

    public func cancelSecureForm(sessionID: String, executionGeneration: Int, promptID: String) async throws -> SecureFormCancelStatus {
        let params = SecureFormWire.cancelParams(sessionID: sessionID, executionGeneration: executionGeneration, promptID: promptID)
        let result = try await call(SecureFormWire.cancelMethod, params.objectValue ?? [:])
        return SecureFormWire.cancelStatus(result)
    }

    public func answerPermission(sessionID: String, promptID: String, decision: ConnectorDecision) async throws -> ConnectorAnswerStatus {
        let params: JSONValue = ["session_id": .string(sessionID), "prompt_id": .string(promptID), "decision": .string(decision.rawValue)]
        let result = try await connection.call(ConnectorAccessWire.answerMethod, params: params)
        guard let status = result["status"]?.stringValue.flatMap(ConnectorAnswerStatus.init(rawValue:)) else {
            throw ChatError.unexpectedResponse(method: ConnectorAccessWire.answerMethod)
        }
        return status
    }
}
