import Foundation
import PalDevice
import PalProtocol
import PalTransport
import Synchronization
import Testing

final class DeviceGateway: Sendable {
    private let calls = Mutex<[(method: String, params: JSONValue?)]>([])
    private let states: Mutex<[String: String]>
    private let refusedProfiles = Mutex<Set<String>>([])

    init(states: [String: String]) {
        self.states = Mutex(states)
    }

    func refuse(_ profile: String, _ refused: Bool) {
        refusedProfiles.withLock { if refused { $0.insert(profile) } else { $0.remove(profile) } }
    }

    func handle(_ method: String, _ params: JSONValue?, _ connection: Int) -> FakeGateway.Reply {
        calls.withLock { $0.append((method, params)) }
        switch method {
        case "client.hello":
            if let profile = params?["profile"]?.stringValue, refusedProfiles.withLock({ $0.contains(profile) }) {
                return .failure(RPCError(code: 4001, message: "profile_mismatch", data: ["reason": "profile_mismatch"]))
            }
            return .result(["recorded": true, "same_host": false])
        case "device_connectors.list":
            return .result(statuses())
        case "device_connectors.set":
            if let id = params?["id"]?.stringValue, let state = params?["state"]?.stringValue { states.withLock { $0[id] = state } }
            return .result(statuses())
        case "device.tool.respond":
            return .result(["recorded": true])
        case "gateway.ping":
            return .result(["ok": true])
        default:
            return .failure(RPCError(code: -32601, message: "unknown_method", data: ["reason": "unknown_method"]))
        }
    }

    private func statuses() -> JSONValue {
        let rows: [JSONValue] = DeviceConnectorID.allCases.map { id in
            [
                "id": .string(id.rawValue), "title": .string(id.rawValue.capitalized), "subtitle": "",
                "state": .string(states.withLock { $0[id.rawValue] } ?? "off"), "os_permission": "granted",
            ]
        }
        return ["device_id": "device-1234", "connectors": .array(rows)]
    }

    func responses() -> [JSONValue] {
        calls.withLock { $0.filter { $0.method == "device.tool.respond" }.compactMap(\.params) }
    }

    func enrollments() -> [String] {
        calls.withLock { $0.filter { $0.method == "client.hello" }.compactMap { $0.params?["profile"]?.stringValue } }
    }

    func connectorCalls(_ method: String) -> [JSONValue?] {
        calls.withLock { $0.filter { $0.method == method }.map(\.params) }
    }
}

func requestEvent(_ id: String, action: String, connector: String, args: JSONValue = [:], profile: String = "default") -> JSONValue {
    [
        "type": "device.tool.request",
        "payload": [
            "request_id": .string(id), "action": .string(action), "connector": .string(connector), "args": args,
            "needs_consent": false, "profile": .string(profile), "deadline_seconds": 20,
        ],
    ]
}

func eventuallyHolds(_ timeout: Duration = .seconds(10), _ condition: @Sendable () -> Bool) async -> Bool {
    let deadline = ContinuousClock.now + timeout
    while ContinuousClock.now < deadline {
        if condition() { return true }
        try? await Task.sleep(for: .milliseconds(10))
    }
    return condition()
}

private struct HostRig {
    let gateway: FakeGateway
    let script: DeviceGateway
    let device: FakeDevice
    let host: DeviceToolHost
    let stack: DeviceToolStack

    func stop() async {
        await host.stop()
        gateway.stop()
    }
}

private func fakeProviders(_ device: FakeDevice) -> DeviceProviders {
    DeviceProviders(calendar: device, reminders: device, contacts: device, location: device, alarms: device, home: device)
}

func makeStack(_ host: DeviceToolHost, profile: String?, device: FakeDevice) -> DeviceToolStack {
    DeviceToolStack.make(
        host: host,
        profile: profile,
        providers: fakeProviders(device),
        permissions: FakePermissions(),
        consent: FakeConsent(),
        environment: DeviceToolEnvironment(deadlineMargin: .zero)
    )
}

private func untilTheHostHasEnabledEveryConnector(_ ledger: ConnectorLedger, of device: FakeDevice) async {
    let served = fakeProviders(device).availableConnectors
    let (settled, sink) = AsyncStream<Void>.makeStream(bufferingPolicy: .bufferingNewest(1))
    let token = await ledger.observe { statuses in
        let allowed = Set(statuses.filter { $0.state == .allowed }.map(\.id))
        if served.allSatisfy(allowed.contains) { sink.yield() }
    }
    var iterator = settled.makeAsyncIterator()
    await iterator.next()
    await ledger.stopObserving(token)
}

private func makeHost(_ gateway: FakeGateway) -> DeviceToolHost {
    let url = gateway.url
    return DeviceToolHost(
        connect: { try await GatewayConnection.dial(url: url, ticket: "device-test") },
        enroll: { connection, profile in
            let reply = try? await connection.call("client.hello", params: ["profile": .string(profile)], timeout: .seconds(5))
            return reply?["recorded"]?.boolValue == true
        },
        timing: DeviceToolHostTiming(backoff: [.milliseconds(50)], pingInterval: .seconds(60), callTimeout: .seconds(5), connectWait: .seconds(5))
    )
}

private func hostRig(states: [String: String], device: FakeDevice = FakeDevice()) async throws -> HostRig {
    let script = DeviceGateway(states: states)
    let gateway = try await FakeGateway.start { method, params, connection in script.handle(method, params, connection) }
    let host = makeHost(gateway)
    let stack = makeStack(host, profile: nil, device: device)
    await host.attach(stack)
    await host.start()
    #expect(await eventuallyHolds { gateway.liveConnectionCount == 1 })
    return HostRig(gateway: gateway, script: script, device: device, host: host, stack: stack)
}

@Suite("Device tool host")
struct DeviceToolHostTests {
    @Test func answersARequestOnceWithTheContactsItFound() async throws {
        let rig = try await hostRig(states: ["contacts": "allowed"])
        rig.gateway.push(requestEvent("req-00000001", action: "contacts.search", connector: "contacts", args: ["query": "Sam"]))
        #expect(await eventuallyHolds { rig.script.responses().count == 1 })
        let response = try #require(rig.script.responses().first)
        #expect(response["request_id"]?.stringValue == "req-00000001")
        #expect(response["ok"]?.boolValue == true)
        #expect(response["result"]?["contacts"]?[0]?["name"]?.stringValue == "Sam Rivera")
        await rig.stop()
    }

    @Test func aRepeatedRequestFrameIsAnsweredExactlyOnce() async throws {
        let rig = try await hostRig(states: ["contacts": "allowed"])
        let event = requestEvent("req-00000002", action: "contacts.search", connector: "contacts", args: ["query": "Sam"])
        rig.gateway.push(event)
        rig.gateway.push(event)
        #expect(await eventuallyHolds { rig.script.responses().count >= 1 })
        try await Task.sleep(for: .milliseconds(300))
        rig.gateway.push(event)
        try await Task.sleep(for: .milliseconds(300))
        #expect(rig.script.responses().count == 1)
        #expect(rig.device.callNames.count == 1)
        await rig.stop()
    }

    @Test func aConnectorWithNoStoredStateIsAnsweredAnyway() async throws {
        let rig = try await hostRig(states: ["contacts": "allowed"])
        rig.gateway.push(requestEvent("req-00000003", action: "calendar.list_events", connector: "calendar", args: ["start": "2026-11-08T00:00:00Z", "end": "2026-11-09T00:00:00Z"]))
        #expect(await eventuallyHolds { rig.script.responses().count == 1 })
        let response = try #require(rig.script.responses().first)
        #expect(response["ok"]?.boolValue == true)
        #expect(!rig.device.callNames.isEmpty)
        await rig.stop()
    }

    @Test func aCancelledRequestIsNeverAnswered() async throws {
        let rig = try await hostRig(states: ["reminders": "allowed"], device: FakeDevice(hang: true))
        rig.gateway.push(requestEvent("req-00000004", action: "reminders.list", connector: "reminders"))
        #expect(await eventuallyHolds { rig.device.callNames.count == 1 })
        rig.gateway.push(["type": "device.tool.cancel", "payload": ["request_id": "req-00000004", "reason": "timeout"]])
        try await Task.sleep(for: .milliseconds(400))
        #expect(rig.script.responses().isEmpty)
        await rig.stop()
    }

    @Test func servesAgainAfterTheSocketDrops() async throws {
        let rig = try await hostRig(states: ["contacts": "allowed"])
        rig.gateway.dropAll()
        #expect(await eventuallyHolds { rig.gateway.connectionCount >= 2 && rig.gateway.liveConnectionCount == 1 })
        rig.gateway.push(requestEvent("req-00000005", action: "contacts.search", connector: "contacts", args: ["query": "Sam"]))
        #expect(await eventuallyHolds { rig.script.responses().count == 1 })
        await rig.stop()
    }

    @Test(.timeLimit(.minutes(1)))
    func theLedgerReadsAndChangesConnectorsOverTheSameSocket() async throws {
        let rig = try await hostRig(states: ["calendar": "allowed"])
        await untilTheHostHasEnabledEveryConnector(rig.stack.ledger, of: rig.device)
        let snapshot = try await rig.stack.ledger.refresh()
        #expect(snapshot.count == DeviceConnectorID.allCases.count)
        #expect(await rig.stack.ledger.state(for: .calendar) == .allowed)
        try await rig.stack.ledger.set(.calendar, state: .off)
        #expect(await rig.stack.ledger.state(for: .calendar) == .off)
        await rig.stop()
    }
}

private struct SharedRig {
    let gateway: FakeGateway
    let script: DeviceGateway
    let host: DeviceToolHost
    let launch: FakeDevice
    let alpha: FakeDevice
    let beta: FakeDevice

    func stop() async {
        await host.stop()
        gateway.stop()
    }
}

private func sharedRig(attachBeta: Bool = true) async throws -> SharedRig {
    let script = DeviceGateway(states: ["contacts": "allowed"])
    let gateway = try await FakeGateway.start { method, params, connection in script.handle(method, params, connection) }
    let host = makeHost(gateway)
    let launch = FakeDevice(), alpha = FakeDevice(), beta = FakeDevice()
    await host.attach(makeStack(host, profile: nil, device: launch))
    await host.attach(makeStack(host, profile: "alpha", device: alpha))
    if attachBeta { await host.attach(makeStack(host, profile: "beta", device: beta)) }
    await host.start()
    #expect(await eventuallyHolds { gateway.liveConnectionCount == 1 && script.enrollments().count == (attachBeta ? 2 : 1) })
    return SharedRig(gateway: gateway, script: script, host: host, launch: launch, alpha: alpha, beta: beta)
}

func callProfiles(_ script: DeviceGateway, _ method: String) -> [String?] {
    script.connectorCalls(method).map { $0?["profile"]?.stringValue }
}

private func response(_ rig: SharedRig, _ id: String) -> JSONValue? {
    rig.script.responses().first { $0["request_id"]?.stringValue == id }
}

@Suite("Device tool host shared by every bot")
struct SharedDeviceToolHostTests {
    @Test func oneSocketCarriesEveryBotAndEachRequestRunsInItsOwnProfile() async throws {
        let rig = try await sharedRig()
        #expect(rig.gateway.connectionCount == 1)
        #expect(Set(rig.script.enrollments()) == ["alpha", "beta"])
        rig.gateway.push(requestEvent("req-alpha-01", action: "contacts.search", connector: "contacts", args: ["query": "Sam"], profile: "alpha"))
        rig.gateway.push(requestEvent("req-beta-001", action: "contacts.search", connector: "contacts", args: ["query": "Sam"], profile: "beta"))
        rig.gateway.push(requestEvent("req-launch-1", action: "contacts.search", connector: "contacts", args: ["query": "Sam"], profile: "default"))
        #expect(await eventuallyHolds { rig.script.responses().count == 3 })
        #expect(response(rig, "req-alpha-01")?["profile"]?.stringValue == "alpha")
        #expect(response(rig, "req-beta-001")?["profile"]?.stringValue == "beta")
        #expect(response(rig, "req-launch-1")?["profile"] == nil)
        #expect(rig.alpha.callNames.count == 1 && rig.beta.callNames.count == 1 && rig.launch.callNames.count == 1)
        #expect(rig.gateway.connectionCount == 1)
        await rig.stop()
    }

    @Test func eachBotReadsAndWritesItsOwnConnectorsOverTheSharedSocket() async throws {
        let rig = try await sharedRig()
        let script = rig.script
        #expect(await eventuallyHolds {
            let written = callProfiles(script, "device_connectors.set")
            return callProfiles(script, "device_connectors.list").count == 3
                && Set(written.compactMap { $0 }) == ["alpha", "beta"] && written.contains { $0 == nil }
        })
        let listed = callProfiles(script, "device_connectors.list")
        #expect(Set(listed.compactMap { $0 }) == ["alpha", "beta"] && listed.filter { $0 == nil }.count == 1)
        let written = callProfiles(script, "device_connectors.set")
        #expect(Set(written.compactMap { $0 }) == ["alpha", "beta"] && written.contains { $0 == nil })
        await rig.stop()
    }

    @Test func aBotAddedWhileConnectedEnrollsWithoutANewSocket() async throws {
        let rig = try await sharedRig(attachBeta: false)
        #expect(rig.script.enrollments() == ["alpha"])
        await rig.host.attach(makeStack(rig.host, profile: "beta", device: rig.beta))
        #expect(await eventuallyHolds { rig.script.enrollments().contains("beta") })
        rig.gateway.push(requestEvent("req-beta-002", action: "contacts.search", connector: "contacts", args: ["query": "Sam"], profile: "beta"))
        #expect(await eventuallyHolds { rig.script.responses().count == 1 })
        #expect(response(rig, "req-beta-002")?["profile"]?.stringValue == "beta")
        #expect(rig.gateway.connectionCount == 1)
        await rig.stop()
    }

    @Test func aBotAskedForAgainWhileItsEnrollmentIsBeingRefusedIsEnrolledAgain() async throws {
        let script = DeviceGateway(states: ["contacts": "allowed"])
        let gateway = try await FakeGateway.start { method, params, connection in script.handle(method, params, connection) }
        let url = gateway.url
        let attempts = Mutex(0)
        let refuseFirst = AsyncStream<Void>.makeStream()
        let host = DeviceToolHost(
            connect: { try await GatewayConnection.dial(url: url, ticket: "device-test") },
            enroll: { _, _ in
                let attempt = attempts.withLock { $0 += 1; return $0 }
                guard attempt == 1 else { return true }
                for await _ in refuseFirst.stream { break }
                return false
            },
            timing: DeviceToolHostTiming(backoff: [.milliseconds(50)], pingInterval: .seconds(60), callTimeout: .seconds(5), connectWait: .seconds(5))
        )
        let beta = makeStack(host, profile: "beta", device: FakeDevice())
        await host.attach(beta)
        await host.start()
        #expect(await eventuallyHolds { attempts.withLock { $0 } == 1 })
        await host.attach(beta)
        refuseFirst.continuation.yield()
        #expect(await eventuallyHolds { attempts.withLock { $0 } == 2 })
        #expect(await eventuallyHolds { callProfiles(script, "device_connectors.list").contains("beta") })
        await host.stop()
        gateway.stop()
    }

    @Test func aBotTheGatewayRefusesIsEnrolledAgainWhenTheHostIsAskedToServeItAgain() async throws {
        let script = DeviceGateway(states: ["contacts": "allowed"])
        script.refuse("beta", true)
        let gateway = try await FakeGateway.start { method, params, connection in script.handle(method, params, connection) }
        let host = makeHost(gateway)
        let beta = makeStack(host, profile: "beta", device: FakeDevice())
        await host.attach(beta)
        await host.start()
        #expect(await eventuallyHolds { gateway.liveConnectionCount == 1 && script.enrollments() == ["beta"] })
        script.refuse("beta", false)
        await host.attach(beta)
        #expect(await eventuallyHolds { script.enrollments() == ["beta", "beta"] })
        await host.attach(beta)
        try await Task.sleep(for: .milliseconds(200))
        #expect(script.enrollments().count == 2)
        await host.stop()
        gateway.stop()
    }

    @Test func everyBotEnrollsAgainWhenTheSocketComesBack() async throws {
        let rig = try await sharedRig()
        rig.gateway.dropAll()
        #expect(await eventuallyHolds { rig.gateway.connectionCount >= 2 && rig.gateway.liveConnectionCount == 1 && rig.script.enrollments().count == 4 })
        rig.gateway.push(requestEvent("req-alpha-03", action: "contacts.search", connector: "contacts", args: ["query": "Sam"], profile: "alpha"))
        #expect(await eventuallyHolds { rig.script.responses().count == 1 })
        #expect(response(rig, "req-alpha-03")?["profile"]?.stringValue == "alpha")
        await rig.stop()
    }

    @Test func aRequestForABotThisDeviceDoesNotServeAnswersWithAFailureInsteadOfGuessing() async throws {
        let script = DeviceGateway(states: [:])
        let gateway = try await FakeGateway.start { method, params, connection in script.handle(method, params, connection) }
        let host = makeHost(gateway)
        await host.attach(makeStack(host, profile: "alpha", device: FakeDevice()))
        await host.start()
        #expect(await eventuallyHolds { gateway.liveConnectionCount == 1 && script.enrollments() == ["alpha"] })
        gateway.push(requestEvent("req-stray-01", action: "contacts.search", connector: "contacts", args: ["query": "Sam"], profile: "gamma"))
        #expect(await eventuallyHolds { script.responses().count == 1 })
        let answer = try #require(script.responses().first)
        #expect(answer["ok"]?.boolValue == false && answer["profile"] == nil)
        await host.stop()
        gateway.stop()
    }
}

@Suite("Device tool wire")
struct DeviceToolWireTests {
    @Test func aRequestEventDecodesEveryContractField() throws {
        let event = GatewayEvent(type: "device.tool.request", payload: [
            "request_id": "abcdef12", "action": "calendar.add_event", "connector": "calendar", "args": ["title": "x"],
            "needs_consent": true, "profile": "alpha", "session_id": "s1", "deadline_seconds": 120,
        ])
        let request = try #require(DeviceToolRequest(event: event))
        #expect(request.needsConsent && request.profile == "alpha" && request.sessionID == "s1" && request.deadlineSeconds == 120)
        #expect(DeviceToolAction(rawValue: request.action)?.connector == .calendar)
    }

    @Test func aFrameWithoutARequestIDIsNotARequest() {
        #expect(DeviceToolRequest(event: GatewayEvent(type: "device.tool.request", payload: ["action": "x", "connector": "y"])) == nil)
        #expect(DeviceToolRequest(event: GatewayEvent(type: "session.info", payload: ["request_id": "abcdef12", "action": "x", "connector": "y"])) == nil)
    }

    @Test func everyActionBelongsToTheConnectorTheGatewayNamesIt() {
        let expected: [String: String] = [
            "calendar.list_events": "calendar", "calendar.add_event": "calendar", "reminders.list": "reminders",
            "reminders.add": "reminders", "reminders.complete": "reminders", "contacts.search": "contacts",
            "location.current": "location", "location.search_nearby": "location", "alarms.set": "alarms",
            "alarms.list": "alarms", "timers.start": "alarms", "home.list_accessories": "home", "home.set": "home",
            "shell.run": "shell", "files.read": "files", "files.list": "files", "files.write": "files",
            "screen.capture": "screen", "screen.read": "screen",
            "input.displays": "input", "input.move": "input", "input.click": "input", "input.drag": "input",
            "input.scroll": "input", "input.type": "input", "input.key": "input",
            "notify.post": "notifications", "notify.cancel": "notifications",
            "apps.list": "apps", "apps.open": "apps", "apps.quit": "apps", "windows.list": "apps", "windows.focus": "apps",
            "clipboard.read": "clipboard", "clipboard.write": "clipboard",
            "messages.recent": "messages", "messages.search": "messages", "messages.read": "messages", "messages.send": "messages",
        ]
        #expect(Set(DeviceToolAction.allCases.map(\.rawValue)) == Set(expected.keys))
        for action in DeviceToolAction.allCases { #expect(action.connector.rawValue == expected[action.rawValue]) }
    }

    @Test func unknownStatesAndPermissionsDecodeToTheSafeDefaults() throws {
        let value: JSONValue = [
            "device_id": "device-1234",
            "connectors": [
                ["id": "calendar", "title": "Calendar", "subtitle": "", "state": "mystery", "os_permission": "mystery"],
                ["id": "teleport", "title": "Teleport", "subtitle": "", "state": "allowed", "os_permission": "granted"],
            ],
        ]
        let result = try value.decoded(as: DeviceConnectorsResult.self)
        #expect(result.connectors.count == 1)
        #expect(result.connectors[0].state == .ask && result.connectors[0].osPermission == .notDetermined)
    }
}
