import Foundation
import PalProtocol
import PalSettings
import PalTransport
import Synchronization
import Testing

private final class Calls: Sendable {
    private let store = Mutex<[(String, JSONValue?)]>([])
    var all: [(String, JSONValue?)] { store.withLock { $0 } }
    func record(_ method: String, _ params: JSONValue?) { store.withLock { $0.append((method, params)) } }
}

private actor Gate {
    private var continuation: CheckedContinuation<Void, Never>?
    private var opened = false

    func wait() async {
        if opened { return }
        await withCheckedContinuation { continuation = $0 }
    }

    func open() {
        opened = true
        continuation?.resume()
        continuation = nil
    }
}

private func api(calls: Calls = Calls(), profile: String? = "default", _ reply: @escaping @Sendable (String) async throws -> JSONValue) -> SettingsAPI {
    SettingsAPI(profile: profile) { method, params in
        calls.record(method, params)
        return try await reply(method)
    }
}

private func status(enabled: Bool, available: Bool = true) -> JSONValue {
    .object(["enabled": .bool(enabled), "available": .bool(available)])
}

private let methodNotFound = GatewayTransportError.rpc(RPCError(code: -32601, message: "unknown method"))
private let storeLocked = GatewayTransportError.rpc(RPCError(code: 5000, message: "locked", data: ["code": "config_locked"]))

@Suite("Codemode wire and API")
struct CodemodeAPITests {
    @Test func decodesTheStatusShape() throws {
        let data = Data(#"{"enabled": true, "available": false}"#.utf8)
        let decoded = try SettingsWire.decoder.decode(SettingsWire.Codemode.self, from: data)
        #expect(decoded == SettingsWire.Codemode(enabled: true, available: false))
    }

    @Test func aMissingFieldIsAnUnexpectedFailureNotADefault() async {
        let client = api { _ in .object(["enabled": .bool(true)]) }
        await #expect(throws: SettingsFailure.unexpected) { try await client.codemodeStatus() }
    }

    @Test func statusIsOwnerLevelEvenWhenTheClientHasAProfile() async throws {
        let calls = Calls()
        let client = api(calls: calls) { _ in status(enabled: false, available: true) }
        let result = try await client.codemodeStatus()
        #expect(result == SettingsWire.Codemode(enabled: false, available: true))
        #expect(calls.all[0].0 == "codemode.status")
        #expect(calls.all[0].1?["profile"] == nil)
    }

    @Test func setSendsOnlyTheEnabledFlagAndNoProfile() async throws {
        let calls = Calls()
        let client = api(calls: calls) { _ in status(enabled: true) }
        let result = try await client.setCodemode(true)
        #expect(result.enabled)
        #expect(calls.all[0].0 == "codemode.set")
        #expect(calls.all[0].1?["enabled"] == true)
        #expect(calls.all[0].1?["profile"] == nil)
    }

    @Test func unknownMethodMapsToUnsupported() async {
        let client = api { _ in throw methodNotFound }
        await #expect(throws: SettingsFailure.unsupported) { try await client.codemodeStatus() }
    }

    @Test func transportDropMapsToOffline() async {
        let client = api { _ in throw GatewayTransportError.timedOut }
        await #expect(throws: SettingsFailure.offline) { try await client.setCodemode(true) }
    }
}

@MainActor
@Suite("Codemode model")
struct CodemodeModelTests {
    @Test func hiddenUntilTheFirstReadLands() async {
        let model = CodemodeModel()
        #expect(model.phase == .hidden)
        await model.load(api: api { _ in status(enabled: true) })
        #expect(model.phase == .ready(SettingsWire.Codemode(enabled: true, available: true)))
        #expect(model.isOn)
    }

    @Test func anOlderGatewayHidesTheRow() async {
        let model = CodemodeModel()
        await model.load(api: api { _ in status(enabled: false) })
        await model.load(api: api { _ in throw methodNotFound })
        #expect(model.phase == .hidden)
    }

    @Test func aFailedFirstReadStaysHiddenAndAFailedRefreshKeepsTheRow() async {
        let model = CodemodeModel()
        await model.load(api: api { _ in throw GatewayTransportError.timedOut })
        #expect(model.phase == .hidden)
        await model.load(api: api { _ in status(enabled: true) })
        await model.load(api: api { _ in throw GatewayTransportError.timedOut })
        #expect(model.phase == .ready(SettingsWire.Codemode(enabled: true, available: true)))
    }

    @Test func savingShowsTheTargetWhileTheCallIsInFlightThenAdoptsTheReply() async {
        let model = CodemodeModel()
        await model.load(api: api { _ in status(enabled: false) })
        let gate = Gate()
        let slow = api { method in
            await gate.wait()
            return status(enabled: method == "codemode.set")
        }
        let task = Task { await model.set(true, api: slow) }
        while model.phase == .ready(SettingsWire.Codemode(enabled: false, available: true)) { await Task.yield() }
        #expect(model.phase == .saving(SettingsWire.Codemode(enabled: true, available: true)))
        #expect(model.isOn)
        await gate.open()
        await task.value
        #expect(model.phase == .ready(SettingsWire.Codemode(enabled: true, available: true)))
        #expect(!model.changeFailed)
    }

    @Test func aFailedChangeRevertsAndFlagsTheFailureUntilTheNextAttempt() async {
        let model = CodemodeModel()
        await model.load(api: api { _ in status(enabled: false) })
        await model.set(true, api: api { _ in throw storeLocked })
        #expect(model.phase == .ready(SettingsWire.Codemode(enabled: false, available: true)))
        #expect(!model.isOn)
        #expect(model.changeFailed)
        await model.set(true, api: api { _ in status(enabled: true) })
        #expect(model.isOn)
        #expect(!model.changeFailed)
    }

    @Test func enablingWithNoConnectedAppsSendsNothing() async {
        let model = CodemodeModel()
        let calls = Calls()
        await model.load(api: api(calls: calls) { _ in status(enabled: false, available: false) })
        await model.set(true, api: api(calls: calls) { _ in status(enabled: true, available: false) })
        #expect(calls.all.map(\.0) == ["codemode.status"])
        #expect(!model.isOn)
        #expect(!model.isAvailable)
        #expect(!model.changeFailed)
    }

    @Test func turningOffStaysPossibleWhenAppsDisappeared() async {
        let model = CodemodeModel()
        await model.load(api: api { _ in status(enabled: true, available: false) })
        await model.set(false, api: api { _ in status(enabled: false, available: false) })
        #expect(model.phase == .ready(SettingsWire.Codemode(enabled: false, available: false)))
    }

    @Test func aSecondChangeWhileSavingIsIgnored() async {
        let model = CodemodeModel()
        await model.load(api: api { _ in status(enabled: false) })
        let gate = Gate()
        let calls = Calls()
        let slow = api(calls: calls) { _ in
            await gate.wait()
            return status(enabled: true)
        }
        let first = Task { await model.set(true, api: slow) }
        while model.phase == .ready(SettingsWire.Codemode(enabled: false, available: true)) { await Task.yield() }
        await model.set(false, api: slow)
        await model.load(api: slow)
        await gate.open()
        await first.value
        #expect(calls.all.map(\.0) == ["codemode.set"])
        #expect(model.isOn)
    }

    @Test func aGatewayThatDropsTheMethodMidChangeHidesTheRow() async {
        let model = CodemodeModel()
        await model.load(api: api { _ in status(enabled: false) })
        await model.set(true, api: api { _ in throw methodNotFound })
        #expect(model.phase == .hidden)
    }
}
