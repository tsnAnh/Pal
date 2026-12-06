import PalProtocol

extension ChatSession {
    public func submitSecureForm(_ card: SecureFormCard, values: [String: SecretString]) async throws -> SecureFormSubmitStatus {
        guard case .live = phase, let api, let sessionID = transcript.sessionID else { throw ChatError.notConnected }
        let provided = Set(values.filter { !$0.value.isEmpty }.keys)
        transcript.noteFormProvided(promptID: card.promptID, fieldIDs: provided)
        timeline.noteFormProvided(promptID: card.promptID, fieldIDs: provided)
        return try await api.submitSecureForm(
            sessionID: sessionID,
            executionGeneration: card.executionGeneration,
            promptID: card.promptID,
            values: values
        )
    }

    public func cancelSecureForm(_ card: SecureFormCard) async throws -> SecureFormCancelStatus {
        guard case .live = phase, let api, let sessionID = transcript.sessionID else { throw ChatError.notConnected }
        return try await api.cancelSecureForm(
            sessionID: sessionID,
            executionGeneration: card.executionGeneration,
            promptID: card.promptID
        )
    }
}
