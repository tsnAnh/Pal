import Foundation
import Observation
import PalProtocol

public enum DiscordAccessKind: String, Sendable, Hashable, CaseIterable {
    case person, role, channel
}

public enum DiscordAccessID {
    public static let digits = 17...20

    public static func parse(_ text: String) -> String? {
        let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard digits.contains(trimmed.count), trimmed.allSatisfy({ $0.isASCII && $0.isNumber }) else { return nil }
        return trimmed
    }
}

extension ChatAudienceWire {
    public var otherPeople: [ChatAudienceMemberWire] { members.filter { $0.id != ownerId } }

    public var isOwnerOnly: Bool { otherPeople.isEmpty && (roleIds ?? []).isEmpty && (channelIds ?? []).isEmpty }

    public func ids(_ kind: DiscordAccessKind) -> [String] {
        switch kind {
        case .person: otherPeople.map(\.id)
        case .role: roleIds ?? []
        case .channel: channelIds ?? []
        }
    }

    public func threadsReplacing(_ thread: ChatDiscordThreadWire) -> [ChatDiscordThreadWire]? {
        guard let threads, threads.contains(where: { $0.threadId == thread.threadId }) else { return nil }
        return threads.map { $0.threadId == thread.threadId ? thread : $0 }
    }

    public func threadsRemoving(_ threadID: String) -> [ChatDiscordThreadWire]? {
        guard let threads, threads.contains(where: { $0.threadId == threadID }) else { return nil }
        return threads.filter { $0.threadId != threadID }
    }
}

@MainActor
@Observable
public final class DiscordAccessModel {
    public enum Phase: Equatable, Sendable {
        case loading
        case ready
        case failed(ChatInstallClientError)
    }

    public enum Problem: Hashable, Sendable {
        case offline
        case changedElsewhere
        case notSaved
        case notDisconnected
    }

    public enum Edit: Hashable, Sendable {
        case add(DiscordAccessKind, String)
        case remove(DiscordAccessKind, String)
        case requireMention(Bool)
        case approve(String)
        case dismiss(String)
        case thread(ChatDiscordThreadWire)
        case removeThread(String)
    }

    public enum Entry: Equatable, Sendable {
        case added
        case invalid
        case alreadyThere
        case notSaved
    }

    public private(set) var phase = Phase.loading
    public private(set) var audience: ChatAudienceWire?
    public private(set) var names = ChatAudienceNamesWire.none
    public private(set) var problem: Problem?
    public private(set) var failedEdit: Edit?
    public private(set) var isSaving = false

    public var listsThreads: Bool { audience?.threads != nil }

    private let client: any ChatMemberClient
    private let installs: any ChatInstallClient
    private var scope: ChatInstallScope?

    public init(client: any ChatMemberClient, installs: any ChatInstallClient) {
        self.client = client
        self.installs = installs
    }

    public func load(scope: ChatInstallScope) async {
        self.scope = scope
        if audience == nil { phase = .loading }
        do {
            audience = try await client.audience(scope)
            phase = .ready
        } catch is CancellationError {
            return
        } catch {
            if audience == nil { phase = .failed(ChatInstallClientError(error)) } else if problem == nil { problem = Self.problem(for: error) }
            return
        }
        await loadNames(scope)
    }

    public func label(_ kind: DiscordAccessKind, _ id: String) -> String {
        let known: String? =
            switch kind {
            case .person: audience?.members.first { $0.id == id }?.name
            case .role: names.roles[id]
            case .channel: names.channels[id]
            }
        return known.flatMap { $0.isEmpty ? nil : $0 } ?? id
    }

    private func loadNames(_ scope: ChatInstallScope) async {
        if let fresh = try? await client.audienceNames(scope) { names = fresh }
    }

    public func refresh() async {
        guard let scope, !isSaving, let fresh = try? await client.audience(scope) else { return }
        if !isSaving, fresh.revision >= (audience?.revision ?? 0) { audience = fresh }
    }

    public func reload() async {
        guard let scope else { return }
        await load(scope: scope)
    }

    public func add(_ kind: DiscordAccessKind, text: String) async -> Entry {
        guard let id = DiscordAccessID.parse(text) else { return .invalid }
        if audience?.ids(kind).contains(id) == true { return .alreadyThere }
        await perform(.add(kind, id))
        return problem == nil ? .added : .notSaved
    }

    public func remove(_ kind: DiscordAccessKind, id: String) async { await perform(.remove(kind, id)) }

    public func setRequireMention(_ value: Bool) async { await perform(.requireMention(value)) }

    public func approve(_ userID: String) async { await perform(.approve(userID)) }

    public func dismiss(_ userID: String) async { await perform(.dismiss(userID)) }

    public func update(_ thread: ChatDiscordThreadWire) async { await perform(.thread(thread)) }

    public func removeThread(_ threadID: String) async { await perform(.removeThread(threadID)) }

    public func retry() async {
        guard let edit = failedEdit else { return }
        await perform(edit)
    }

    public func disconnect() async -> Bool {
        guard let scope, !isSaving else { return false }
        isSaving = true
        dismissProblem()
        defer { isSaving = false }
        do {
            try await installs.revoke(scope)
            return true
        } catch is CancellationError {
            return false
        } catch {
            problem = .notDisconnected
            return false
        }
    }

    public func dismissProblem() {
        problem = nil
        failedEdit = nil
    }

    private func perform(_ edit: Edit) async {
        guard await save(edit), case .add(let kind, _) = edit, kind != .person, let scope else { return }
        await loadNames(scope)
    }

    private func save(_ edit: Edit) async -> Bool {
        guard let scope, let current = audience, !isSaving else { return false }
        isSaving = true
        dismissProblem()
        defer { isSaving = false }
        do {
            audience = try await send(edit, current, scope)
            return true
        } catch is CancellationError {
        } catch {
            problem = Self.problem(for: error)
            failedEdit = edit
            if !ChatInstallClientError(error).isUnreachable, let fresh = try? await client.audience(scope) { audience = fresh }
        }
        return false
    }

    private func send(_ edit: Edit, _ current: ChatAudienceWire, _ scope: ChatInstallScope) async throws -> ChatAudienceWire {
        switch edit {
        case .add(let kind, let id):
            return try await client.setAudience(scope, Self.change(kind, current.ids(kind).filter { $0 != id } + [id], current))
        case .remove(let kind, let id):
            return try await client.setAudience(scope, Self.change(kind, current.ids(kind).filter { $0 != id }, current))
        case .requireMention(let value):
            return try await client.setAudience(scope, ChatAudienceChange(policy: .listed, requireMention: value, expectedRevision: current.revision))
        case .approve(let id):
            return try await client.approve(scope, userId: id, expectedRevision: current.revision)
        case .dismiss(let id):
            return try await client.dismiss(scope, userId: id)
        case .thread(let thread):
            return try await sendThreads(current.threadsReplacing(thread), current, scope)
        case .removeThread(let id):
            return try await sendThreads(current.threadsRemoving(id), current, scope)
        }
    }

    private func sendThreads(_ threads: [ChatDiscordThreadWire]?, _ current: ChatAudienceWire, _ scope: ChatInstallScope) async throws -> ChatAudienceWire {
        guard let threads else { return current }
        return try await client.setAudience(scope, ChatAudienceChange(policy: .listed, threads: threads, expectedRevision: current.revision))
    }

    private static func change(_ kind: DiscordAccessKind, _ ids: [String], _ current: ChatAudienceWire) -> ChatAudienceChange {
        switch kind {
        case .person: ChatAudienceChange(policy: .listed, members: ids, expectedRevision: current.revision)
        case .role: ChatAudienceChange(policy: .listed, roleIds: ids, expectedRevision: current.revision)
        case .channel: ChatAudienceChange(policy: .listed, channelIds: ids, expectedRevision: current.revision)
        }
    }

    private static func problem(for error: any Error) -> Problem {
        let known = ChatInstallClientError(error)
        if known == .staleRevision { return .changedElsewhere }
        return known.isUnreachable ? .offline : .notSaved
    }
}
