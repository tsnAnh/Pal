import Foundation
import PalProtocol
import PalTransport

extension ChatSession {
    public func slashCommands() async throws -> [SlashItem] {
        guard case .live = phase, let api, let sessionID = transcript.sessionID else { throw ChatError.notConnected }
        return try await api.slashCommands(sessionID: sessionID)
    }

    public func pathCompletions(word: String) async throws -> [FileRefItem] {
        guard case .live = phase, let api, let sessionID = transcript.sessionID else { throw ChatError.notConnected }
        return try await api.pathCompletions(sessionID: sessionID, word: word)
    }

    public func attachImage(_ data: Data, filename: String) async throws -> StagedImage {
        guard case .live = phase, let api, let sessionID = transcript.sessionID else { throw ChatError.notConnected }
        return try await api.attachImage(sessionID: sessionID, data: data, filename: filename)
    }

    public func imageAsset(ref: String, thumbnail: Bool) async throws -> Data {
        try await assetAPI().libraryAsset(ref: ref, thumbnail: thumbnail)
    }

    public func fileAsset(ref: String) async throws -> Data {
        try await assetAPI().libraryFile(ref: ref, maxBytes: Self.fileDownloadLimit)
    }

    public func fileAvailability(ref: String) async throws -> FileAvailability {
        do {
            _ = try await assetAPI().libraryFile(ref: ref, maxBytes: 1)
            return .available
        } catch {
            switch ImageLoadFailure.rpcCode(of: error) {
            case 4152: return .available
            case 4151: return .unavailable
            default: throw error
            }
        }
    }

    private static let fileDownloadLimit = FileLoadFailure.downloadLimitBytes

    func assetAPI() async throws -> SessionAPI {
        if api == nil { _ = await awaitState { if case .live = $0.phase { true } else { false } } }
        try Task.checkCancellation()
        guard let api else { throw ChatError.notConnected }
        return api
    }

    public func attachFile(_ data: Data, name: String, mime: String) async throws -> StagedFile {
        guard case .live = phase, let api, let sessionID = transcript.sessionID else { throw ChatError.notConnected }
        return try await api.attachFile(sessionID: sessionID, data: data, name: name, mime: mime)
    }

    public func answerClarify(_ prompt: PendingPrompt, answer: String) async throws {
        guard case .live = phase, let api, let sessionID = transcript.sessionID else { throw ChatError.notConnected }
        _ = try await api.respondToClarify(
            sessionID: sessionID,
            executionGeneration: prompt.executionGeneration,
            promptID: prompt.promptID,
            answer: answer
        )
    }

    public func react(to target: ReactionTarget, emoji: String?) async throws -> String? {
        guard case .live = phase, let api, let sessionID = transcript.sessionID else { throw ChatError.notConnected }
        return try await api.react(sessionID: sessionID, target: target, emoji: emoji)
    }

    public func answerApproval(_ prompt: PendingPrompt, choice: String, editedText: String? = nil) async throws {
        guard case .live = phase, let api, let sessionID = transcript.sessionID else { throw ChatError.notConnected }
        _ = try await api.respondToApproval(
            sessionID: sessionID,
            executionGeneration: prompt.executionGeneration,
            promptID: prompt.promptID,
            choice: choice,
            editedText: editedText
        )
    }

    public func answerConnection(
        opID: String,
        target: String,
        decision: ConnectionDecision,
        now: Date = Date()
    ) async throws {
        guard case .live = phase, let api, let sessionID = transcript.sessionID else { throw ChatError.notConnected }
        guard let card = transcript.connectionCard(opID: opID),
              let row = card.operation.targets.first(where: { $0.name == target }),
              card.decisions(for: row, now: now).contains(decision)
        else { throw ChatError.connectionNotActionable }
        do {
            try await api.respondToConnection(
                sessionID: sessionID,
                opID: opID,
                targets: [ConnectionAnswer(name: target, decision: decision)]
            )
        } catch {
            await settleRefusedConnection(api: api, sessionID: sessionID, opID: opID, error: error)
            throw error
        }
    }

    private func settleRefusedConnection(api: SessionAPI, sessionID: String, opID: String, error: any Error) async {
        if case GatewayTransportError.rpc(let rpc) = error, rpc.code == Self.unknownOperationCode || rpc.reasonCode == "unknown_operation" {
            transcript.lapseConnection(opID: opID)
            timeline.lapseConnection(opID: opID)
        } else if let status = try? await api.connectionStatus(sessionID: sessionID, opID: opID), transcript.sessionID == sessionID {
            transcript.noteConnection(status)
            timeline.noteConnection(status)
        } else {
            return
        }
        publishLive()
    }

    public func interrupt() async throws {
        guard case .live = phase, let api, let sessionID = transcript.sessionID else { throw ChatError.notConnected }
        try await api.interrupt(sessionID: sessionID, executionGeneration: transcript.executionGeneration)
    }

    public func steer(_ text: String) async throws -> SteerStatus {
        guard case .live = phase, let api, let sessionID = transcript.sessionID else { throw ChatError.notConnected }
        return try await api.steer(sessionID: sessionID, text: text, executionGeneration: transcript.executionGeneration)
    }
}
