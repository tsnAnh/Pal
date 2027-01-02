import Foundation
import Observation
import PalProtocol

public enum PullRequestStatusPhase: Sendable, Equatable {
    case idle
    case loading
    case loaded
    case failed
    case unsupported
    case revoked
}

public struct PullRequestStatusClient: Sendable {
    public var list: @Sendable (_ sessionID: String) async throws -> PullRequestListing

    public init(list: @escaping @Sendable (_ sessionID: String) async throws -> PullRequestListing) {
        self.list = list
    }

    public init(service: PullRequestStatusService, profile: String) {
        self.init { sessionID in try await service.list(profile: profile, sessionID: sessionID) }
    }
}

public enum PullRequestStatusSignal: Sendable, Equatable {
    case connected
    case disconnected
    case changed(PullRequestStatusChangedPayload)
}

@MainActor
@Observable
public final class PullRequestStatusModel {
    public private(set) var phase = PullRequestStatusPhase.idle
    public private(set) var board = PullRequestBoard()
    public private(set) var updatedAt: Date?
    public private(set) var hadRequests = false
    public private(set) var isDoneExpanded = false
    private var isGatewayLive = false
    private var isConnected = true
    private var isReloadFailing = false

    @ObservationIgnored private var sessionID: String?
    @ObservationIgnored private var newestLoad = 0

    private let profile: String
    private let client: PullRequestStatusClient

    public init(profile: String, client: PullRequestStatusClient) {
        self.profile = profile
        self.client = client
    }

    public var isLive: Bool { isGatewayLive && isConnected && !isReloadFailing }

    public func follow(sessionID: String) {
        self.sessionID = sessionID
    }

    public func toggleDone() {
        isDoneExpanded.toggle()
    }

    public func load() async {
        guard let sessionID else { return }
        newestLoad += 1
        let mine = newestLoad
        if phase == .idle || phase == .failed { phase = .loading }
        do {
            let listing = try await client.list(sessionID)
            guard mine == newestLoad else { return }
            apply(listing)
        } catch is CancellationError {
            if mine == newestLoad, phase == .loading { phase = .idle }
        } catch {
            guard mine == newestLoad else { return }
            if phase == .loaded { isReloadFailing = true }
            if phase == .loading { phase = .failed }
        }
    }

    public func run(_ signals: AsyncStream<PullRequestStatusSignal>) async {
        for await signal in signals {
            await receive(signal)
        }
    }

    public func receive(_ signal: PullRequestStatusSignal) async {
        switch signal {
        case .connected:
            isConnected = true
            await load()
        case .disconnected:
            isConnected = false
            if phase == .idle { await load() }
        case .changed(let payload):
            guard payload.profile == profile, payload.sessionID == sessionID else { return }
            await load()
        }
    }

    private func apply(_ listing: PullRequestListing) {
        switch listing {
        case .unsupported:
            forget(.unsupported)
        case .accessLost:
            forget(.revoked)
        case .page(let page):
            board = PullRequestBoard(page.requests)
            updatedAt = page.fetchedAt ?? updatedAt
            hadRequests = hadRequests || !board.isEmpty
            isGatewayLive = page.isLive
            isReloadFailing = false
            phase = .loaded
        }
    }

    private func forget(_ next: PullRequestStatusPhase) {
        board = PullRequestBoard()
        updatedAt = nil
        isGatewayLive = false
        isReloadFailing = false
        isDoneExpanded = false
        phase = next
    }
}
