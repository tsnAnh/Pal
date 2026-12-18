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
}
