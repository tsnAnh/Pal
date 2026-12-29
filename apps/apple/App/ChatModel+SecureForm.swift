import PalChat
import PalProtocol

extension ChatModel {
    func submitSecureForm(_ card: SecureFormCard, _ submission: SecureFormSubmission) async throws -> SecureFormSubmitStatus {
        guard let session else { throw ChatError.notConnected }
        return try await session.submitSecureForm(card, values: submission.values)
    }

    func cancelSecureForm(_ card: SecureFormCard) async throws -> SecureFormCancelStatus {
        guard let session else { throw ChatError.notConnected }
        return try await session.cancelSecureForm(card)
    }

    func answerPermission(_ card: SecureFormCard, _ decision: ConnectorDecision) async throws -> ConnectorAnswerStatus {
        guard let session else { throw ChatError.notConnected }
        return try await session.answerPermission(card, decision: decision)
    }
}
