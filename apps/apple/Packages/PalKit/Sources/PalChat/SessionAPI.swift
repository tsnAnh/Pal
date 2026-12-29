import Foundation
import PalClient
import PalProtocol
import PalTransport

public enum ChatError: Error, Sendable, Equatable {
    case notConnected
    case unexpectedResponse(method: String)
    case titleNotApplied
    case attachmentRefused
    case noBotChat
    case connectionNotActionable
    case clarifyExpired
}

struct LibraryAssetPayload: Decodable {
    var dataBase64: String

    enum CodingKeys: String, CodingKey {
        case dataBase64 = "data_base64"
    }
}

public struct StagedImage: Decodable, Sendable, Hashable {
    public var attached: Bool
    public var path: String
    public var mime: String
    public var name: String
    public var text: String?

    public var promptAttachment: PromptAttachment { PromptAttachment(path: path, mime: mime) }
}

public struct StagedFile: Decodable, Sendable, Hashable {
    public var attached: Bool
    public var name: String
    public var path: String
    public var refText: String

    enum CodingKeys: String, CodingKey {
        case attached
        case name
        case path
        case refText = "ref_text"
    }
}

public struct PromptAttachment: Codable, Sendable, Hashable {
    public var path: String
    public var mime: String

    public init(path: String, mime: String) {
        self.path = path
        self.mime = mime
    }
}

public enum SteerStatus: String, Sendable, Equatable {
    case queued
    case rejected
}

public protocol ChatConnector: Sendable {
    func connect() async throws -> GatewayConnection
    func connect(profile: String) async throws -> GatewayConnection
}

extension ChatConnector {
    public func connect(profile: String) async throws -> GatewayConnection {
        try await connect()
    }
}

public struct PalClientConnector: ChatConnector {
    public let client: PalClient

    public init(client: PalClient) {
        self.client = client
    }

    public func connect() async throws -> GatewayConnection {
        try await client.connect()
    }

    public func connect(profile: String) async throws -> GatewayConnection {
        try await client.connect(profile: profile)
    }
}

public struct SharedClientConnector: ChatConnector {
    public let client: PalClient

    public init(client: PalClient) {
        self.client = client
    }

    public func connect() async throws -> GatewayConnection {
        try await client.shared()
    }

    public func connect(profile: String) async throws -> GatewayConnection {
        try await client.connect(profile: profile)
    }
}

public enum ReactionTarget: Sendable, Hashable {
    case row(Int)
    case newest(role: String)
}

public struct SessionAPI: Sendable {
    public let connection: GatewayConnection
    public let profile: String
    private let answersServerRequests: Bool
    let stuckRelease = StuckAdmissionRelease()

    public init(connection: GatewayConnection, profile: String, answersServerRequests: Bool = false) {
        self.connection = connection
        self.profile = profile
        self.answersServerRequests = answersServerRequests
    }

    public func supportsClarifyBatch() async -> Bool {
        if let known = connection.negotiatedClarifyBatch { return known }
        var params: [String: JSONValue] = [:]
        if answersServerRequests { params["server_requests"] = true }
        let reply = try? await connection.call("client.capabilities", params: .object(params))
        let supported = reply?["canonical_clarify_batch"]?.boolValue ?? false
        connection.recordClarifyBatch(supported)
        return supported
    }

    public func list(title: String, includeHidden: Bool = true) async throws -> [SessionListRow] {
        let result = try await call("session.list", [
            "title": .string(title),
            "include_hidden": .bool(includeHidden),
        ])
        return try decode(SessionListResult.self, result, "session.list").sessions
    }

    public func create(title: String, requestID: String, hidden: Bool) async throws -> SessionSnapshot {
        let result = try await call("session.create", [
            "title": .string(title),
            "hidden": .bool(hidden),
            "request_id": .string(requestID),
            "source": .string(RuntimeDescription.createSource(advertised: connection.negotiatedRuntime)),
        ])
        return try decode(SessionSnapshot.self, result, "session.create")
    }

    public func resume(sessionID: String, omitMessages: Bool = false) async throws -> SessionSnapshot {
        var params = resumeParams(sessionID: sessionID)
        if omitMessages, supportsTimeline { params["omit_messages"] = .bool(true) }
        let result = try await call("session.resume", params)
        let snapshot = try decode(SessionSnapshot.self, result, "session.resume")
        releaseStuck(snapshot.pending, sessionID: snapshot.sessionID)
        return snapshot
    }

    public func eventsSince(sessionID: String, lastSequence: Int, replayEpoch: String) async throws -> EventsSinceResult {
        let result = try await call("session.events.since", [
            "session_id": .string(sessionID),
            "last_sequence": .int(lastSequence),
            "replay_epoch": .string(replayEpoch),
        ])
        return try decode(EventsSinceResult.self, result, "session.events.since")
    }

    public func submit(
        sessionID: String,
        text: String,
        submissionID: String,
        attachments: [PromptAttachment] = [],
        hidden: Bool = false,
        voiceTurn: Bool = false
    ) async throws -> AdmissionStatus {
        var params: [String: JSONValue] = [
            "session_id": .string(sessionID),
            "text": .string(text),
            "submission_id": .string(submissionID),
        ]
        if !attachments.isEmpty {
            params["attachments"] = .array(attachments.map { ["path": .string($0.path), "mime": .string($0.mime)] })
        }
        if hidden { params["display_kind"] = "hidden" }
        if voiceTurn { params["voice_turn"] = true }
        if await supportsClarifyBatch() { params["clarify_batch"] = true }
        let result = try await call("prompt.submit", params)
        return try decode(AdmissionStatus.self, result, "prompt.submit")
    }

    /// The commands and skills the `/` picker offers; `session_id` scopes project-local skills to the chat.
    public func slashCommands(sessionID: String) async throws -> [SlashItem] {
        let result = try await call("commands.catalog", ["session_id": .string(sessionID)])
        return SlashCatalog.parse(result)
    }

    /// The files and folders `word` (`@` plus what the user typed) completes to, listed by the gateway
    /// from the chat's own working folder.
    public func pathCompletions(sessionID: String, word: String) async throws -> [FileRefItem] {
        let result = try await call("complete.path", ["session_id": .string(sessionID), "word": .string(word)])
        return FileRefCatalog.parse(result)
    }

    public func attachImage(sessionID: String, data: Data, filename: String) async throws -> StagedImage {
        let result = try await call("image.attach_bytes", [
            "session_id": .string(sessionID),
            "content_base64": .string(data.base64EncodedString()),
            "filename": .string(filename),
        ])
        let staged = try decode(StagedImage.self, result, "image.attach_bytes")
        guard staged.attached else { throw ChatError.attachmentRefused }
        return staged
    }

    public func libraryAsset(ref: String, thumbnail: Bool) async throws -> Data {
        let result = try await call("library.asset", [
            "asset_ref": .string(ref),
            "thumbnail": .bool(thumbnail),
            "max_bytes": .int(16_000_000),
        ])
        let wire = try decode(LibraryAssetPayload.self, result, "library.asset")
        guard let data = Data(base64Encoded: wire.dataBase64), !data.isEmpty else {
            throw ChatError.unexpectedResponse(method: "library.asset")
        }
        return data
    }

    public func libraryFile(ref: String, maxBytes: Int) async throws -> Data {
        let result = try await call("library.asset", [
            "asset_ref": .string(ref),
            "thumbnail": .bool(false),
            "max_bytes": .int(maxBytes),
        ])
        let wire = try decode(LibraryAssetPayload.self, result, "library.asset")
        guard let data = Data(base64Encoded: wire.dataBase64) else {
            throw ChatError.unexpectedResponse(method: "library.asset")
        }
        return data
    }

    public func attachFile(sessionID: String, data: Data, name: String, mime: String) async throws -> StagedFile {
        let result = try await call("file.attach", [
            "session_id": .string(sessionID),
            "data_url": .string("data:\(mime);base64,\(data.base64EncodedString())"),
            "name": .string(name),
        ])
        let staged = try decode(StagedFile.self, result, "file.attach")
        guard staged.attached else { throw ChatError.attachmentRefused }
        return staged
    }

    public func respondToClarify(
        sessionID: String,
        executionGeneration: Int,
        promptID: String,
        answer: String
    ) async throws -> PromptResponseResult {
        if promptID.hasPrefix(PendingPrompt.requestIDPrefix) {
            try await lockClarify(requestID: promptID, questionID: PendingPrompt.soleQuestionID, answer: answer.isEmpty ? nil : answer)
            return PromptResponseResult(status: "resolved", promptID: promptID)
        }
        let result = try await call("clarify.respond", [
            "session_id": .string(sessionID),
            "execution_generation": .int(executionGeneration),
            "prompt_id": .string(promptID),
            "answer": .string(answer),
        ])
        return try decode(PromptResponseResult.self, result, "clarify.respond")
    }

    public func lockClarify(requestID: String, questionID: String, answer: String?) async throws {
        let result = try await call("clarify.lock", [
            "request_id": .string(requestID),
            "question_id": .string(questionID),
            "answer": answer.map(JSONValue.string) ?? .null,
        ])
        guard result["status"]?.stringValue == "ok" else { throw ChatError.clarifyExpired }
    }

    public func respondToApproval(
        sessionID: String,
        executionGeneration: Int,
        promptID: String,
        choice: String,
        editedText: String? = nil
    ) async throws -> PromptResponseResult {
        var params: [String: JSONValue] = [
            "session_id": .string(sessionID),
            "execution_generation": .int(executionGeneration),
            "prompt_id": .string(promptID),
            "choice": .string(choice),
        ]
        if choice == "once", let editedText { params["edited_text"] = .string(editedText) }
        let result = try await call("approval.respond", params)
        return try decode(PromptResponseResult.self, result, "approval.respond")
    }

    public func react(sessionID: String, target: ReactionTarget, emoji: String?) async throws -> String? {
        var params: [String: JSONValue] = ["session_id": .string(sessionID), "emoji": emoji.map(JSONValue.string) ?? .null]
        switch target {
        case .row(let id): params["row_id"] = .int(id)
        case .newest(let role): params["newest_role"] = .string(role)
        }
        let result = try await call("message.react", params)
        let reactions = result["reactions"]?.arrayValue ?? []
        return reactions.first { $0["author"]?.stringValue == "user" }?["emoji"]?.stringValue
    }

    public func interrupt(sessionID: String, executionGeneration: Int) async throws {
        _ = try await call("session.interrupt", [
            "session_id": .string(sessionID),
            "execution_generation": .int(executionGeneration),
        ])
    }

    public func resolveUnknown(sessionID: String, admissionID: String, executionGeneration: Int) async throws -> AdmissionStatus {
        let result = try await call("prompt.resolve_unknown", [
            "session_id": .string(sessionID),
            "admission_id": .string(admissionID),
            "execution_generation": .int(executionGeneration),
        ])
        return try decode(AdmissionStatus.self, result, "prompt.resolve_unknown")
    }

    public func steer(sessionID: String, text: String, executionGeneration: Int) async throws -> SteerStatus {
        let result = try await call("session.steer", [
            "session_id": .string(sessionID),
            "text": .string(text),
            "execution_generation": .int(executionGeneration),
        ])
        return SteerStatus(rawValue: result["status"]?.stringValue ?? "") ?? .rejected
    }

    public func profiles() async throws -> ProfilesListResult {
        let result = try await connection.call("profiles.list", params: ["include_sessions": true])
        return try decode(ProfilesListResult.self, result, "profiles.list")
    }

    func call(_ method: String, _ params: [String: JSONValue]) async throws -> JSONValue {
        var scoped = params
        scoped["profile"] = .string(profile)
        return try await connection.call(method, params: .object(scoped))
    }

    func decode<T: Decodable>(_ type: T.Type, _ value: JSONValue, _ method: String) throws -> T {
        do {
            return try value.decoded(as: type)
        } catch {
            throw ChatError.unexpectedResponse(method: method)
        }
    }
}

public struct RefusalReason: Sendable, Equatable {
    public static let permanentReasons: Set<String> = [
        "permission_denied", "invalid_params", "admission_conflict", "profile_mismatch",
    ]

    public var reason: String
    public var isPermanent: Bool

    public init?(_ error: any Error) {
        switch error {
        case GatewayTransportError.rpc(let rpc):
            reason = rpc.data?["reason"]?.stringValue ?? rpc.message
            isPermanent = rpc.data?["reason"]?.stringValue.map(Self.permanentReasons.contains) ?? false
        default:
            return nil
        }
    }
}
