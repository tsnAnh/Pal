import Foundation
import PalProtocol
import PalTransport

public actor ReportOutbox {
    public typealias Call = @Sendable (_ method: String, _ params: JSONValue) async throws -> JSONValue

    public enum EnqueueError: Error, Equatable {
        case tooManyUnsent
        case wrongAccount
        case invalidReport
        case storageFailed
    }

    private let store: ReportDiskStore
    private let accountID: String
    private let call: Call
    private let now: @Sendable () -> Date
    private let feed = ReportChangeFeed()
    private var items: [String: StoredReport] = [:]
    private var loaded = false
    private var flushing = false
    private var statusPass: Task<Void, Never>?

    public init(directory: URL, accountID: String, call: @escaping Call, now: @escaping @Sendable () -> Date = { Date() }) {
        store = ReportDiskStore(directory: directory)
        self.accountID = accountID
        self.call = call
        self.now = now
    }

    public nonisolated func changes() -> AsyncStream<Void> { feed.stream() }

    public func reports() -> [StoredReport] {
        load()
        return items.values.sorted { ($0.createdAt, $0.key) > ($1.createdAt, $1.key) }
    }

    public func enqueue(_ report: OutgoingReport) throws {
        load()
        guard report.accountID == accountID else { throw EnqueueError.wrongAccount }
        guard ReportDiskStore.isValidKey(report.key) else { throw EnqueueError.invalidReport }
        guard items[report.key] == nil else { return }
        guard items.values.filter({ !$0.delivery.isSent }).count < ReportLimits.maxUnsent else { throw EnqueueError.tooManyUnsent }
        do {
            try store.save(report)
        } catch {
            store.remove(report.key)
            throw EnqueueError.storageFailed
        }
        items[report.key] = StoredReport(report)
        feed.announce()
    }

    public func flush() async {
        load()
        guard !flushing else { return }
        flushing = true
        defer { flushing = false }
        var attempted: Set<String> = []
        while !Task.isCancelled, let next = reports().reversed().first(where: { $0.delivery == .waiting && !attempted.contains($0.key) }) {
            attempted.insert(next.key)
            guard await send(next.key) else { break }
        }
    }

    public func retry(_ key: String) async {
        load()
        guard case .failed? = items[key]?.delivery else { return }
        update(key) { $0.delivery = .waiting }
        await flush()
    }

    public func discard(_ key: String) {
        load()
        items[key] = nil
        store.remove(key)
        feed.announce()
    }

    public func refreshStatuses() async {
        let previous = statusPass
        let pass = Task {
            await previous?.value
            await pollStatuses()
        }
        statusPass = pass
        await pass.value
    }

    private func pollStatuses() async {
        load()
        let due = reports().filter { $0.delivery.isSent && !$0.expired && $0.firstSeen[ReportState.newBuild.rawValue] == nil }
        for report in due {
            guard let number = report.delivery.number else { continue }
            do {
                let reply = try await call(ReportStatusPoll.method, ["report": .int(number)])
                if let status = Self.status(from: reply) { record(status, for: report.key) }
            } catch GatewayTransportError.rpc(let refusal) {
                if refusal.code == 4404, refusal.reasonCode == "not_found" { update(report.key) { $0.expired = true } }
            } catch {
                return
            }
        }
    }

    public func prune() {
        load()
        let cutoff = now().addingTimeInterval(-ReportLimits.sentRetention)
        let sent = items.values.filter { $0.delivery.isSent }.sorted { ($0.createdAt, $0.key) > ($1.createdAt, $1.key) }
        let doomed = sent.enumerated().filter { index, report in index >= ReportLimits.maxSent || (report.sentAt ?? report.createdAt) < cutoff }
        for (_, report) in doomed {
            items[report.key] = nil
            store.remove(report.key)
        }
        if !doomed.isEmpty { feed.announce() }
    }

    private func load() {
        guard !loaded else { return }
        loaded = true
        for report in store.loadAll() where report.accountID == accountID { items[report.key] = report }
    }

    private func send(_ key: String) async -> Bool {
        guard let report = items[key], let payload = store.payload(of: report) else {
            update(key) { $0.delivery = .failed(reason: "unreadable") }
            return true
        }
        update(key) { $0.delivery = .sending }
        do {
            let reply = try await call(OutgoingReport.sendMethod, payload.params())
            guard let number = reply["report"]?.intValue else {
                update(key) { $0.delivery = .failed(reason: "bad_reply") }
                return true
            }
            update(key) {
                $0.delivery = .sent(number: number)
                $0.sentAt = now()
            }
            if items[key] != nil { store.dropPayload(key) }
            prune()
            return true
        } catch GatewayTransportError.rpc(let refusal) {
            update(key) { $0.delivery = .failed(reason: refusal.reasonCode ?? "code_\(refusal.code)") }
            return true
        } catch GatewayTransportError.encoding {
            update(key) { $0.delivery = .failed(reason: "encoding") }
            return true
        } catch {
            update(key) { $0.delivery = .waiting }
            return false
        }
    }

    private func record(_ status: ReportStatus, for key: String) {
        update(key) { report in
            report.status = status
            if report.firstSeen[status.state.rawValue] == nil { report.firstSeen[status.state.rawValue] = now() }
        }
    }

    private func update(_ key: String, _ change: (inout StoredReport) -> Void) {
        guard var report = items[key] else { return }
        change(&report)
        items[key] = report
        try? store.update(report)
        feed.announce()
    }

    private static func status(from reply: JSONValue) -> ReportStatus? {
        guard let raw = reply["state"]?.stringValue, let state = ReportState(rawValue: raw), let received = reply["received_at"]?.doubleValue
        else { return nil }
        return ReportStatus(
            state: state, joined: reply["joined"]?.intValue ?? 0, workaround: reply["workaround"]?.stringValue,
            receivedAt: Date(timeIntervalSince1970: received)
        )
    }
}

private extension JSONValue {
    var doubleValue: Double? {
        switch self {
        case .double(let value): value
        case .int(let value): Double(value)
        default: nil
        }
    }
}
