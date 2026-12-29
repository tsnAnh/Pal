import Foundation
import PalAuth
import PalClient
import PalProtocol
import PalREST
import PalRoster
@testable import PalTransport
import Synchronization
import Testing

private struct TicketTransport: HTTPTransport {
    func send(_ request: URLRequest) async throws -> HTTPResult {
        let body = Data(#"{"ticket":"sharing-test-ticket","ttl_seconds":60}"#.utf8)
        let response = HTTPURLResponse(url: request.url!, statusCode: 200, httpVersion: nil, headerFields: nil)!
        return HTTPResult(data: body, response: response)
    }
}

private let quickPolicy = DialPolicy(base: .milliseconds(60), ceiling: .milliseconds(400))

private func palClient(
    for gateway: FakeGateway,
    options: GatewayDialOptions = GatewayDialOptions(),
    policy: DialPolicy = quickPolicy
) throws -> PalClient {
    let port = try #require(gateway.url.port)
    let base = try GatewayBaseURL(validating: "http://127.0.0.1:\(port)")
    let tokens = TokenSet(accessToken: "access-token-1", refreshToken: "refresh-token-1", expiresAt: Date().addingTimeInterval(3600))
    let auth = try AuthSession(store: InMemoryCredentialStore(StoredCredentials(baseURL: base, tokens: tokens)), transport: TicketTransport())
    return PalClient(auth: auth, transport: TicketTransport(), dialOptions: options, dialPolicy: policy)
}

private func startGateway() async throws -> FakeGateway {
    try await FakeGateway.start { method, _, _ in
        switch method {
        case "runtime.describe": .result(["instance_id": "i1", "profile_id": "p1", "authority_epoch": 1, "capabilities": []])
        case "profiles.list": .result(["profiles": []])
        default: .result([:])
        }
    }
}

private func scratchFaults() -> FaultStore {
    FaultStore(fileURL: FileManager.default.temporaryDirectory.appendingPathComponent("sharing-faults-\(UUID().uuidString).json"))
}

private func eventually(_ condition: @Sendable () -> Bool) async -> Bool {
    for _ in 0..<100 {
        if condition() { return true }
        try? await Task.sleep(for: .milliseconds(50))
    }
    return condition()
}

@Suite("One socket per gateway scope")
struct GatewaySharingTests {
    @Test func concurrentCallersDuringAConnectShareOneSocket() async throws {
        let fake = try await startGateway()
        fake.setReadyDelay { _ in .milliseconds(300) }
        let client = try palClient(for: fake)
        let leases = try await withThrowingTaskGroup(of: GatewayConnection.self) { group in
            for _ in 0..<12 { group.addTask { try await client.shared() } }
            var all: [GatewayConnection] = []
            for try await lease in group { all.append(lease) }
            return all
        }
        #expect(fake.connectionCount == 1)
        for lease in leases { _ = try await lease.call("profiles.list") }
        #expect(fake.connectionCount == 1)
        fake.stop()
        for lease in leases { await lease.close() }
    }

    @Test func closingOneLeaseKeepsTheSocketForTheOthersAndTheLastOneClosesIt() async throws {
        let fake = try await startGateway()
        let client = try palClient(for: fake, options: GatewayDialOptions(idleGrace: .milliseconds(100)))
        let first = try await client.shared()
        let second = try await client.shared()
        #expect(fake.connectionCount == 1)
        await first.close()
        _ = try await second.call("profiles.list")
        #expect(fake.liveConnectionCount == 1)
        await second.close()
        #expect(await eventually { fake.liveConnectionCount == 0 })
        let reopened = try await client.shared()
        #expect(fake.connectionCount == 2)
        await reopened.close()
        fake.stop()
    }

    @Test func aSlowReadyFrameDoesNotTearDownASocketThatKeepsAnswering() async throws {
        let fake = try await startGateway()
        fake.setReadyDelay { _ in .milliseconds(1200) }
        let options = GatewayDialOptions(readyTimeout: .milliseconds(400), readyCeiling: .seconds(4))
        let connection = try await GatewayConnection.dial(url: fake.url, ticket: "t", options: options)
        #expect(fake.connectionCount == 1)
        _ = try await connection.call("profiles.list")
        await connection.close()
        fake.stop()
    }

    @Test func aSocketThatNeverGetsReadyIsStillAbandonedAtTheCeiling() async throws {
        let fake = try await startGateway()
        fake.setReadyDelay { _ in nil }
        let clock = ManualClock()
        let window = Duration.milliseconds(300)
        let ceiling = Duration.seconds(1)
        let options = GatewayDialOptions(readyTimeout: window, readyCeiling: ceiling, clock: clock)
        let started = clock.now
        let failure = await withTaskGroup(of: (any Error)?.self) { group in
            group.addTask {
                do { _ = try await GatewayConnection.dial(url: fake.url, ticket: "t", options: options) } catch { return error }
                return nil
            }
            group.addTask {
                #expect(await eventually { fake.liveConnectionCount == 1 })
                await fake.awaitPong(from: 0)
                var wake: UInt64 = 1
                while !Task.isCancelled {
                    await clock.untilSleeperNumber(wake)
                    if Task.isCancelled { break }
                    clock.advance(by: window)
                    wake += 1
                }
                return nil
            }
            let dialed = await group.next() ?? nil
            group.cancelAll()
            return dialed
        }
        #expect(failure as? GatewayTransportError == .timedOut)
        let elapsed = started.duration(to: clock.now)
        #expect(elapsed > ceiling - window)
        #expect(elapsed <= ceiling)
        fake.stop()
    }

    @Test func aSlowGatewayDoesNotCauseASocketStorm() async throws {
        let fake = try await startGateway()
        fake.setReadyDelay { index in index < 3 ? nil : .zero }
        let options = GatewayDialOptions(readyTimeout: .milliseconds(250), readyCeiling: .milliseconds(250))
        let client = try palClient(for: fake, options: options)
        let leases = try await withThrowingTaskGroup(of: GatewayConnection.self) { group in
            for _ in 0..<12 {
                group.addTask {
                    var lastError: (any Error)?
                    for _ in 0..<12 {
                        do { return try await client.shared() } catch {
                            lastError = error
                            try await Task.sleep(for: .milliseconds(20))
                        }
                    }
                    throw lastError ?? CancellationError()
                }
            }
            var all: [GatewayConnection] = []
            for try await lease in group { all.append(lease) }
            return all
        }
        #expect(leases.count == 12)
        #expect(fake.connectionCount <= 4)
        #expect(await eventually { fake.liveConnectionCount == 1 })
        for lease in leases { await lease.close() }
        fake.stop()
    }

    @Test func requestsDuringAReconnectWaitForTheSocketInsteadOfFailingOffline() async throws {
        let fake = try await startGateway()
        let faults = scratchFaults()
        let client = try palClient(for: fake, options: GatewayDialOptions(faults: faults))
        let held = try await client.shared()
        _ = try await held.call("profiles.list")
        fake.setReadyDelay { _ in .milliseconds(400) }
        fake.dropAll()
        let before = fake.connectionCount
        let answers = try await withThrowingTaskGroup(of: JSONValue.self) { group in
            for _ in 0..<20 { group.addTask { try await client.call("profiles.list") } }
            var all: [JSONValue] = []
            for try await answer in group { all.append(answer) }
            return all
        }
        #expect(answers.count == 20)
        #expect(fake.connectionCount - before == 1)
        let offline = await faults.records().filter { $0.reason == "offline" }
        #expect(offline.isEmpty)
        await held.close()
        await client.shutdown()
        fake.stop()
    }

    @Test func aSocketThatFailedASendIsNotLeasedAgainBeforeItsReceiveFails() async throws {
        let fake = try await startGateway()
        let client = try palClient(for: fake)
        let held = try await client.shared()
        await held.socket.sendFailed(0)
        #expect(held.socketClosed)
        #expect(await held.lease() == nil)
        _ = try await client.call("profiles.list")
        #expect(fake.connectionCount == 2)
        #expect(await eventually { fake.liveConnectionCount == 1 })
        await held.close()
        await client.shutdown()
        fake.stop()
    }

    @Test func shuttingTheClientDownClosesEverySharedSocketAndRefusesNewOnes() async throws {
        let fake = try await startGateway()
        let client = try palClient(for: fake)
        let one = try await client.shared()
        let two = try await client.shared()
        await client.shutdown()
        #expect(await eventually { fake.liveConnectionCount == 0 })
        let closedFlags = [await one.isClosed, await two.isClosed]
        #expect(closedFlags == [true, true])
        await #expect(throws: GatewayTransportError.self) { _ = try await client.shared() }
        fake.stop()
    }
}

@Suite("Dial gate")
struct DialGateTests {
    @Test func aGatewayFaultMakesTheNextDialWaitOutABackoff() async throws {
        let gate = DialGate(policy: DialPolicy(base: .milliseconds(200), ceiling: .seconds(1)), jitter: { 1.0 })
        await #expect(throws: GatewayTransportError.timedOut) {
            try await gate.run { throw GatewayTransportError.timedOut }
        }
        #expect(await gate.consecutiveFailures == 1)
        let clock = ContinuousClock()
        let started = clock.now
        try await gate.run {}
        #expect(clock.now - started >= .milliseconds(170))
        #expect(await gate.consecutiveFailures == 0)
    }

    @Test func onlyOneProbeDialsWhileTheGatewayIsFailing() async throws {
        let gate = DialGate(policy: DialPolicy(base: .milliseconds(20), ceiling: .milliseconds(60)), jitter: { 1.0 })
        _ = try? await gate.run { throw GatewayTransportError.timedOut }
        let inFlight = Mutex(0)
        let widest = Mutex(0)
        await withTaskGroup(of: Void.self) { group in
            for _ in 0..<6 {
                group.addTask {
                    _ = try? await gate.run {
                        let now = inFlight.withLock { count -> Int in
                            count += 1
                            return count
                        }
                        widest.withLock { $0 = max($0, now) }
                        try? await Task.sleep(for: .milliseconds(30))
                        inFlight.withLock { $0 -= 1 }
                        throw GatewayTransportError.timedOut
                    }
                }
            }
        }
        #expect(widest.withLock { $0 } == 1)
    }

    @Test func refusalsThatRetryingCannotFixDoNotBackOff() async throws {
        let gate = DialGate(policy: DialPolicy(base: .seconds(5), ceiling: .seconds(5)), jitter: { 1.0 })
        await #expect(throws: GatewayTransportError.closed(.unauthorized)) {
            try await gate.run { throw GatewayTransportError.closed(.unauthorized) }
        }
        #expect(await gate.consecutiveFailures == 0)
        let clock = ContinuousClock()
        let started = clock.now
        try await gate.run {}
        #expect(clock.now - started < .seconds(1))
    }

    @Test func aCancelledWaiterLeavesTheQueue() async throws {
        let gate = DialGate(policy: DialPolicy(base: .seconds(5), ceiling: .seconds(5)), jitter: { 1.0 })
        _ = try? await gate.run { throw GatewayTransportError.timedOut }
        let waiter = Task { try await gate.run {} }
        try await Task.sleep(for: .milliseconds(50))
        waiter.cancel()
        await #expect(throws: CancellationError.self) { try await waiter.value }
    }
}

@Suite("Roster fan-out on a lost socket")
struct RosterFanOutTests {
    @Test func aSocketLostMidFanOutFailsTheRefreshInsteadOfPublishingAnEmptyRoster() async throws {
        let fake = try await startGateway()
        let faults = scratchFaults()
        let connection = try await GatewayConnection.dial(url: fake.url, ticket: "t", options: GatewayDialOptions(faults: faults))
        let rows: [JSONValue] = (1...5).map { ["name": .string("bot-\($0)")] }
        let call: GatewayCall = { method, params in
            if method == "profiles.list" {
                await connection.abort()
                return ["profiles": .array(rows)]
            }
            return try await connection.call(method, params: params)
        }
        await #expect(throws: GatewayTransportError.self) { _ = try await RosterSnapshotFetcher.fetch(call: call) }
        let offline = await faults.records().filter { $0.reason == "offline" }
        #expect(offline.isEmpty)
        fake.stop()
    }
}
