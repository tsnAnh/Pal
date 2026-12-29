import Foundation
import Observation
import PalProtocol

public struct RoutineOfferCard: Identifiable, Sendable, Equatable {
    public enum Phase: Sendable, Equatable {
        case waiting
        case sending(RoutineOfferChoice)
        case failed(RoutineOfferFailure)
        case added(isScheduled: Bool)
        case declined
        case ended
    }

    public let offer: RoutineOffer
    public let phase: Phase
    public let isExpanded: Bool

    public var id: String { offer.id }

    public init(offer: RoutineOffer, phase: Phase, isExpanded: Bool = false) {
        self.offer = offer
        self.phase = phase
        self.isExpanded = isExpanded
    }

    public var isOpen: Bool {
        switch phase {
        case .waiting, .sending, .failed: true
        case .added, .declined, .ended: false
        }
    }
}

public struct RoutineOfferClient: Sendable {
    public var list: @Sendable () async throws -> RoutineOfferPage?
    public var answer: @Sendable (RoutineOfferChoice, _ id: String) async throws -> RoutineOfferReply
    public var setEnabled: @Sendable (Bool) async throws -> Bool

    public init(
        list: @escaping @Sendable () async throws -> RoutineOfferPage?,
        answer: @escaping @Sendable (RoutineOfferChoice, _ id: String) async throws -> RoutineOfferReply,
        setEnabled: @escaping @Sendable (Bool) async throws -> Bool
    ) {
        self.list = list
        self.answer = answer
        self.setEnabled = setEnabled
    }

    public init(service: RoutineOfferService, profile: String) {
        self.init(
            list: { try await service.list(profile: profile) },
            answer: { choice, id in try await service.answer(choice, offer: id, profile: profile) },
            setEnabled: { try await service.setEnabled($0, profile: profile) }
        )
    }
}

public enum RoutineOfferSignal: Sendable, Equatable {
    case connected
    case changed(RoutineOffersChangedPayload)
}

@MainActor
@Observable
public final class RoutineOffersModel {
    private enum Answer: Equatable {
        case sending(RoutineOfferChoice)
        case failed(RoutineOfferFailure)
    }

    public private(set) var offers: [RoutineOffer] = []
    public private(set) var isEnabled: Bool?
    public private(set) var isSwitching = false
    private var answers: [String: Answer] = [:]
    private var unscheduled: Set<String> = []
    private var expanded: Set<String> = []

    @ObservationIgnored public var onChange: () -> Void = {}
    @ObservationIgnored private var newestLoad = 0

    private let client: RoutineOfferClient
    private let cache: SurfaceCache?
    private let cacheKey: SurfaceKey

    public init(botName: String, client: RoutineOfferClient, cache: SurfaceCache? = nil) {
        self.client = client
        self.cache = cache
        cacheKey = .screen("routine-offers", bot: botName)
    }

    public var cards: [RoutineOfferCard] {
        offers.map { RoutineOfferCard(offer: $0, phase: phase(of: $0), isExpanded: expanded.contains($0.id)) }
    }

    public var openCards: [RoutineOfferCard] { cards.filter(\.isOpen) }

    public var acceptedJobs: Set<String> { Set(offers.compactMap { $0.status == .accepted ? $0.jobID : nil }) }

    public func restore() async {
        guard offers.isEmpty, let cached = await cache?.value([RoutineOffer].self, cacheKey), offers.isEmpty else { return }
        offers = cached
        onChange()
    }

    public func load() async {
        newestLoad += 1
        let mine = newestLoad
        guard let page = try? await client.list(), mine == newestLoad else { return }
        if !isSwitching { isEnabled = page.isEnabled }
        let merged = merge(page)
        guard merged != offers else { return }
        offers = merged
        forgetMissing()
        publish()
    }

    public func run(_ signals: AsyncStream<RoutineOfferSignal>) async {
        await restore()
        for await signal in signals {
            if case .changed(let payload) = signal { receive(payload) }
            await load()
        }
    }

    public func receive(_ payload: RoutineOffersChangedPayload) {
        let before = offers
        for change in payload.offers { settle(change.id, as: change.status) }
        if offers != before { publish() }
    }

    public func toggleDetails(_ id: String) {
        if expanded.remove(id) == nil { expanded.insert(id) }
        onChange()
    }

    public func answer(_ choice: RoutineOfferChoice, _ id: String) async {
        guard let offer = offers.first(where: { $0.id == id }), RoutineOfferCard(offer: offer, phase: phase(of: offer)).isOpen else { return }
        if case .sending? = answers[id] { return }
        if choice == .decline, answers[id] == .failed(.timePassed) {
            answers[id] = nil
            settle(id, as: .expired)
            publish()
            return
        }
        answers[id] = .sending(choice)
        onChange()
        do {
            apply(try await client.answer(choice, id), to: id)
        } catch {
            answers[id] = nil
        }
        publish()
    }

    @discardableResult
    public func setEnabled(_ enabled: Bool) async -> Bool {
        guard let previous = isEnabled, !isSwitching, previous != enabled else { return true }
        isSwitching = true
        isEnabled = enabled
        defer { isSwitching = false }
        do {
            isEnabled = try await client.setEnabled(enabled)
            await load()
            return true
        } catch {
            isEnabled = previous
            return error is CancellationError
        }
    }

    private func phase(of offer: RoutineOffer) -> RoutineOfferCard.Phase {
        switch offer.status {
        case .accepted: return .added(isScheduled: !unscheduled.contains(offer.id))
        case .dismissed: return .declined
        case .expired where answers[offer.id] != .failed(.timePassed), .unknown: return .ended
        case .pending, .expired: break
        }
        return switch answers[offer.id] {
        case .sending(let choice): .sending(choice)
        case .failed(let failure): .failed(failure)
        case nil: .waiting
        }
    }

    private func apply(_ reply: RoutineOfferReply, to id: String) {
        switch reply {
        case .added(let jobID, let firstRunAt, let isScheduled):
            if !isScheduled { unscheduled.insert(id) }
            settle(id, as: .accepted, jobID: jobID, firstRunAt: firstRunAt)
        case .declined: settle(id, as: .dismissed)
        case .ended: settle(id, as: .expired)
        case .failed(let failure):
            answers[id] = .failed(failure)
        }
        if case .failed = reply { return }
        answers[id] = nil
    }

    private func settle(_ id: String, as status: RoutineOfferStatus, jobID: String? = nil, firstRunAt: Date? = nil) {
        guard let index = offers.firstIndex(where: { $0.id == id }), Self.follows(status, offers[index].status) else { return }
        offers[index].status = status
        if let jobID { offers[index].jobID = jobID }
        if let firstRunAt { offers[index].firstRunAt = firstRunAt }
        if status == .accepted || status == .dismissed { answers[id] = nil }
    }

    private static func follows(_ next: RoutineOfferStatus, _ current: RoutineOfferStatus) -> Bool {
        switch current {
        case .pending: next != .unknown
        case .expired, .unknown: next == .accepted || next == .dismissed || next == .expired
        case .accepted, .dismissed: next == current
        }
    }

    private func merge(_ page: RoutineOfferPage) -> [RoutineOffer] {
        let known = Dictionary(offers.map { ($0.id, $0) }, uniquingKeysWith: { first, _ in first })
        let listed = page.offers.map { row in
            guard let held = known[row.id], !Self.follows(row.status, held.status) else { return row }
            return held
        }
        guard !page.includesSettled else { return listed }
        let ids = Set(listed.map(\.id))
        return offers.filter { $0.status != .pending && !ids.contains($0.id) } + listed
    }

    private func forgetMissing() {
        let ids = Set(offers.map(\.id))
        answers = answers.filter { ids.contains($0.key) }
        for offer in offers where offer.status == .accepted || offer.status == .dismissed { answers[offer.id] = nil }
        unscheduled.formIntersection(ids)
        expanded.formIntersection(ids)
    }

    private func publish() {
        cache?.persist(offers, cacheKey)
        onChange()
    }
}
