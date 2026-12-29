import Foundation
import PalProtocol
import PalTransport

public struct RoutineOffer: Identifiable, Sendable, Equatable, Codable {
    public let id: String
    public let title: String
    public let when: String
    public let task: String
    public let sendsTo: String
    public let toolCallID: String?
    public internal(set) var status: RoutineOfferStatus
    public internal(set) var jobID: String?
    public internal(set) var firstRunAt: Date?

    public init(
        id: String, title: String, when: String = "", task: String = "", sendsTo: String = "", toolCallID: String? = nil,
        status: RoutineOfferStatus = .pending, jobID: String? = nil, firstRunAt: Date? = nil
    ) {
        self.id = id
        self.title = title
        self.when = when
        self.task = task
        self.sendsTo = sendsTo
        self.toolCallID = toolCallID
        self.status = status
        self.jobID = jobID
        self.firstRunAt = firstRunAt
    }

    init?(_ wire: RoutineOfferRowWire) {
        guard wire.status != .unknown else { return nil }
        self.init(
            id: wire.id, title: wire.title, when: wire.when ?? "", task: wire.task ?? "", sendsTo: wire.sendsTo ?? "",
            toolCallID: wire.toolCallID.flatMap { $0.isEmpty ? nil : $0 }, status: wire.status, jobID: wire.jobID,
            firstRunAt: wire.firstRunAt.flatMap(LibraryTimestamp.parse)
        )
    }
}

public struct RoutineOfferPage: Sendable, Equatable {
    public var offers: [RoutineOffer]
    public var isEnabled: Bool?
    public var includesSettled: Bool

    public init(offers: [RoutineOffer], isEnabled: Bool? = nil, includesSettled: Bool = true) {
        self.offers = offers
        self.isEnabled = isEnabled
        self.includesSettled = includesSettled
    }
}

public enum RoutineOfferChoice: Sendable, Equatable {
    case add
    case decline
}

public enum RoutineOfferFailure: Sendable, Equatable {
    case timePassed
    case impossible
    case offline
    case busy
    case notDeclined
}

public enum RoutineOfferReply: Sendable, Equatable {
    case added(jobID: String?, firstRunAt: Date?, isScheduled: Bool)
    case declined
    case ended
    case failed(RoutineOfferFailure)
}

public struct RoutineOfferService: Sendable {
    private static let methodNotFound = -32601
    private static let invalidParams: Set<Int> = [4000, 4001]

    private let gateway: BotsGateway

    public init(gateway: BotsGateway) {
        self.gateway = gateway
    }

    public func list(profile: String) async throws -> RoutineOfferPage? {
        do {
            return try await page(profile, [RoutineOfferWire.includeSettledParam: true], includesSettled: true)
        } catch GatewayTransportError.rpc(let rpc) where rpc.code == Self.methodNotFound {
            return nil
        } catch GatewayTransportError.rpc(let rpc) where Self.invalidParams.contains(rpc.code) {
            return try await page(profile, [:], includesSettled: false)
        }
    }

    public func answer(_ choice: RoutineOfferChoice, offer id: String, profile: String) async throws -> RoutineOfferReply {
        let method = choice == .add ? RoutineOfferWire.acceptMethod : RoutineOfferWire.dismissMethod
        do {
            let result = try await gateway.scoped(method, profile: profile, ["id": .string(id)])
            return Self.reply(try gateway.decoded(RoutineOfferAnswerWire.self, result), to: choice)
        } catch {
            guard let failure = BotsError.surface(error) as? BotsError else { throw error }
            guard choice == .add else { return .failed(.notDeclined) }
            return .failed(failure == .unavailable ? .offline : .busy)
        }
    }

    public func setEnabled(_ enabled: Bool, profile: String) async throws -> Bool {
        do {
            let result = try await gateway.scoped(RoutineOfferWire.setEnabledMethod, profile: profile, ["enabled": .bool(enabled)])
            return try gateway.decoded(RoutineOfferSwitchWire.self, result).enabled
        } catch {
            throw BotsError.surface(error)
        }
    }

    static func reply(_ wire: RoutineOfferAnswerWire, to choice: RoutineOfferChoice) -> RoutineOfferReply {
        switch wire.status {
        case .accepted:
            return .added(
                jobID: wire.jobID, firstRunAt: wire.firstRunAt.flatMap(LibraryTimestamp.parse), isScheduled: wire.reason != .notScheduled
            )
        case .dismissed: return .declined
        case .expired: return choice == .add ? .failed(.timePassed) : .ended
        case .pending, .unknown, nil: break
        }
        switch wire.reason {
        case .notFound: return .ended
        case .invalidJob: return .failed(.impossible)
        default: return .failed(choice == .add ? .busy : .notDeclined)
        }
    }

    private func page(_ profile: String, _ params: [String: JSONValue], includesSettled: Bool) async throws -> RoutineOfferPage {
        let result = try await gateway.scoped(RoutineOfferWire.listMethod, profile: profile, params)
        let wire = try gateway.decoded(RoutineOfferListWire.self, result)
        return RoutineOfferPage(offers: wire.offers.compactMap(RoutineOffer.init), isEnabled: wire.enabled, includesSettled: includesSettled)
    }
}
