import Foundation
import PalProtocol
import PalTransport

public struct PullRequestCheck: Sendable, Equatable {
    public let name: String
    public let step: String?
    public let result: PullRequestCheckResult

    public init(name: String, step: String? = nil, result: PullRequestCheckResult) {
        self.name = name
        self.step = step
        self.result = result
    }
}

public enum PullRequestChecks: Sendable, Equatable {
    case unreadable
    case denied
    case runs([PullRequestCheck])

    init(_ wire: PullRequestCheckSetWire?) {
        guard let wire else {
            self = .unreadable
            return
        }
        guard wire.access == .granted else {
            self = .denied
            return
        }
        guard wire.complete == true else {
            self = .unreadable
            return
        }
        self = .runs((wire.runs ?? []).map {
            PullRequestCheck(name: $0.name ?? "", step: $0.step, result: $0.result ?? .unknown)
        })
    }
}

public struct PullRequestDetails: Sendable, Equatable {
    public let repository: String
    public let number: Int?
    public let title: String
    public let state: PullRequestState
    public let author: String?
    public let headBranch: String?
    public let baseBranch: String?
    public let additions: Int?
    public let deletions: Int?
    public let changedFiles: Int?
    public let mergedAt: Date?
    public let closedAt: Date?
    public let checks: PullRequestChecks

    public var shortRepository: String {
        repository.split(separator: "/").last.map(String.init) ?? repository
    }

    init(_ wire: PullRequestItemWire) {
        repository = wire.repo ?? ""
        number = wire.number
        title = wire.title ?? ""
        state = wire.state ?? .unknown
        author = wire.author
        headBranch = wire.headBranch
        baseBranch = wire.baseBranch
        additions = wire.additions
        deletions = wire.deletions
        changedFiles = wire.changedFiles
        mergedAt = wire.mergedAt.flatMap(LibraryTimestamp.parse)
        closedAt = wire.closedAt.flatMap(LibraryTimestamp.parse)
        checks = PullRequestChecks(wire.checks)
    }
}

public struct PullRequest: Identifiable, Sendable, Equatable {
    public let url: String
    public let details: PullRequestDetails?

    public var id: String { url }

    init(_ wire: PullRequestItemWire) {
        url = wire.url
        details = wire.access == .granted ? PullRequestDetails(wire) : nil
    }
}

public struct PullRequestPage: Sendable, Equatable {
    public let requests: [PullRequest]
    public let fetchedAt: Date?
    public let isLive: Bool
}

public enum PullRequestListing: Sendable, Equatable {
    case unsupported
    case accessLost
    case page(PullRequestPage)
}

public struct PullRequestStatusService: Sendable {
    private static let unavailableCodes: Set<Int> = [-32601, 4180]
    private static let lostCodes: Set<Int> = [4403, 4064]
    private static let lostReasons: Set<String> = ["permission_denied", "profile_mismatch"]

    private let gateway: BotsGateway

    public init(gateway: BotsGateway) {
        self.gateway = gateway
    }

    public func list(profile: String, sessionID: String) async throws -> PullRequestListing {
        do {
            let result = try await gateway.scoped(PullRequestWire.listMethod, profile: profile, ["session_id": .string(sessionID)])
            let wire = try gateway.decoded(PullRequestListWire.self, result)
            return .page(PullRequestPage(
                requests: wire.items.map(PullRequest.init), fetchedAt: wire.fetchedAt.flatMap(LibraryTimestamp.parse),
                isLive: wire.live ?? false
            ))
        } catch GatewayTransportError.rpc(let rpc) where Self.unavailableCodes.contains(rpc.code) {
            return .unsupported
        } catch GatewayTransportError.rpc(let rpc) where Self.isAccessLoss(rpc) {
            return .accessLost
        }
    }

    private static func isAccessLoss(_ rpc: RPCError) -> Bool {
        lostCodes.contains(rpc.code) || lostReasons.contains(rpc.reasonCode ?? rpc.message)
    }
}
