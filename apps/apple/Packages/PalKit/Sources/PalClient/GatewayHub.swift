import Foundation
import PalProtocol
import PalTransport

struct GatewayLinkKey: Hashable, Sendable {
    let profile: String?
    let role: ReachRole
}

private struct LeaseRaced: Error {}

actor GatewayHub {
    typealias Dial = @Sendable () async throws -> GatewayConnection

    private struct Waiter {
        let id: UUID
        let continuation: CheckedContinuation<GatewayConnection, any Error>
    }

    private let maxWaitingCalls: Int
    private let clock = ContinuousClock()
    private var templates: [GatewayLinkKey: GatewayConnection] = [:]
    private var flights: [GatewayLinkKey: [Waiter]] = [:]
    private var waitingCalls = 0
    private var isShutDown = false

    init(maxWaitingCalls: Int = 256) {
        self.maxWaitingCalls = maxWaitingCalls
    }

    func lease(_ key: GatewayLinkKey, dial: @escaping Dial) async throws -> GatewayConnection {
        var lastRace: any Error = GatewayTransportError.closed(.lost)
        for _ in 0..<3 {
            do { return try await attempt(key, dial: dial) } catch let race as LeaseRaced { lastRace = race }
        }
        throw lastRace
    }

    func call(
        _ key: GatewayLinkKey,
        dial: @escaping Dial,
        method: String,
        params: JSONValue?,
        timeout: Duration,
        recordingFaults: Bool = true
    ) async throws -> JSONValue {
        let deadline = clock.now + timeout
        var reconnected = false
        while true {
            let connection = try await waitForConnection(key, dial: dial, within: deadline - clock.now)
            do {
                let result = try await connection.call(
                    method, params: params, timeout: deadline - clock.now, retryingOnLoss: !reconnected, recordingFaults: recordingFaults
                )
                await connection.close()
                return result
            } catch GatewayTransportError.closed(let reason) where !reconnected && reason != .normal {
                reconnected = true
                await connection.close()
            } catch {
                await connection.close()
                throw error
            }
        }
    }

    func shutdown() async {
        isShutDown = true
        let open = Array(templates.values)
        templates.removeAll()
        let stranded = flights
        flights.removeAll()
        for waiters in stranded.values {
            for waiter in waiters { waiter.continuation.resume(throwing: GatewayTransportError.closed(.normal)) }
        }
        for connection in open { await connection.closeForEveryone() }
    }

    private func waitForConnection(_ key: GatewayLinkKey, dial: @escaping Dial, within limit: Duration) async throws -> GatewayConnection {
        guard limit > .zero else { throw GatewayTransportError.timedOut }
        guard waitingCalls < maxWaitingCalls else { throw GatewayTransportError.closed(.tryAgainLater) }
        waitingCalls += 1
        defer { waitingCalls -= 1 }
        do {
            return try await Deadline.run(limit) { try await self.lease(key, dial: dial) }
        } catch is DeadlineExceeded {
            throw GatewayTransportError.timedOut
        }
    }

    private func attempt(_ key: GatewayLinkKey, dial: @escaping Dial) async throws -> GatewayConnection {
        try Task.checkCancellation()
        guard !isShutDown else { throw GatewayTransportError.closed(.normal) }
        let id = UUID()
        return try await withTaskCancellationHandler {
            try await withCheckedThrowingContinuation { (continuation: CheckedContinuation<GatewayConnection, any Error>) in
                join(key, Waiter(id: id, continuation: continuation), dial: dial)
            }
        } onCancel: {
            Task { await self.leave(key, id) }
        }
    }

    private func join(_ key: GatewayLinkKey, _ waiter: Waiter, dial: @escaping Dial) {
        if flights[key] != nil {
            flights[key]?.append(waiter)
            return
        }
        flights[key] = [waiter]
        Task {
            let outcome: Result<(connection: GatewayConnection, dialed: Bool), any Error>
            if let open = await self.openTemplate(key) {
                outcome = .success((open, false))
            } else {
                do { outcome = .success((try await dial(), true)) } catch { outcome = .failure(error) }
            }
            await self.land(key, outcome)
        }
    }

    private func openTemplate(_ key: GatewayLinkKey) -> GatewayConnection? {
        guard let template = templates[key], !template.socketClosed else {
            templates[key] = nil
            return nil
        }
        return template
    }

    private func land(_ key: GatewayLinkKey, _ outcome: Result<(connection: GatewayConnection, dialed: Bool), any Error>) async {
        let waiters = flights.removeValue(forKey: key) ?? []
        switch outcome {
        case .failure(let error):
            for waiter in waiters { waiter.continuation.resume(throwing: error) }
        case .success(let landed):
            if isShutDown {
                await landed.connection.closeForEveryone()
                for waiter in waiters { waiter.continuation.resume(throwing: GatewayTransportError.closed(.normal)) }
                return
            }
            templates[key] = landed.connection
            if landed.dialed { await landed.connection.anchor() }
            for waiter in waiters {
                if let lease = await landed.connection.lease() {
                    waiter.continuation.resume(returning: lease)
                } else {
                    templates[key] = nil
                    waiter.continuation.resume(throwing: LeaseRaced())
                }
            }
        }
    }

    private func leave(_ key: GatewayLinkKey, _ id: UUID) {
        guard let index = flights[key]?.firstIndex(where: { $0.id == id }) else { return }
        flights[key]?.remove(at: index).continuation.resume(throwing: CancellationError())
    }
}
