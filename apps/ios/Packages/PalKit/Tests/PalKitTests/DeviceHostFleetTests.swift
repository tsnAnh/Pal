import Foundation
import PalDevice
import PalProtocol
import PalTransport
import Synchronization
import Testing

private final class ProbeCount: Sendable {
    private let total = Mutex(0)
    var count: Int { total.withLock { $0 } }
    func record() { total.withLock { $0 += 1 } }
}

private struct FleetRig {
    let gateways: [String: FakeGateway]
    let scripts: [String: DeviceGateway]
    let devices: [String: FakeDevice]
    let fleet: DeviceHostFleet
    let probes: ProbeCount

    func stop() async {
        await fleet.stop()
        for gateway in gateways.values { gateway.stop() }
    }
}

private func fleetRig(profiles: [String], refusesProfileHello: Bool, advertises: Bool?) async throws -> FleetRig {
    var gateways: [String: FakeGateway] = [:], scripts: [String: DeviceGateway] = [:], devices: [String: FakeDevice] = [:]
    for name in refusesProfileHello ? profiles : ["shared"] {
        let script = DeviceGateway(states: ["contacts": "allowed"])
        for profile in profiles { script.refuse(profile, refusesProfileHello) }
        gateways[name] = try await FakeGateway.start { method, params, connection in script.handle(method, params, connection) }
        scripts[name] = script
    }
    for profile in profiles { devices[profile] = FakeDevice() }
    let urls = gateways.mapValues(\.url)
    let probes = ProbeCount()
    let fleet = DeviceHostFleet(
        dial: { profile in
            let name = refusesProfileHello ? profile ?? "default" : "shared"
            guard let url = urls[name] else { throw DeviceToolHostError.offline }
            return try await GatewayConnection.dial(url: url, ticket: "fleet-test")
        },
        enroll: { connection, profile in
            let reply = try? await connection.call("client.hello", params: ["profile": .string(profile)], timeout: .seconds(5))
            return reply?["recorded"]?.boolValue == true
        },
        supportsProfileScope: {
            probes.record()
            return advertises
        },
        timing: DeviceToolHostTiming(backoff: [.milliseconds(50)], pingInterval: .seconds(60), callTimeout: .seconds(5), connectWait: .seconds(5))
    )
    return FleetRig(gateways: gateways, scripts: scripts, devices: devices, fleet: fleet, probes: probes)
}

private func serve(_ rig: FleetRig, profiles: [String?]) async {
    for profile in profiles {
        guard let host = await rig.fleet.host(for: profile) else { continue }
        await host.attach(makeStack(host, profile: profile, device: rig.devices[profile ?? "default"] ?? FakeDevice()))
        await host.start()
    }
}

@Suite("Device hosts on an old or new gateway")
struct DeviceHostFleetTests {
    @Test func aGatewayThatPredatesProfileScopeGetsOneSocketPerBotAndEveryBotAnswers() async throws {
        let rig = try await fleetRig(profiles: ["default", "alpha", "beta"], refusesProfileHello: true, advertises: false)
        await serve(rig, profiles: [nil, "alpha", "beta"])
        #expect(await eventuallyHolds { rig.gateways.values.allSatisfy { $0.liveConnectionCount == 1 } })
        for name in ["alpha", "beta"] {
            rig.gateways[name]?.push(requestEvent("req-\(name)-0001", action: "contacts.search", connector: "contacts", args: ["query": "Sam"], profile: name))
        }
        #expect(await eventuallyHolds { ["alpha", "beta"].allSatisfy { rig.scripts[$0]?.responses().count == 1 } })
        #expect(rig.devices["alpha"]?.callNames.count == 1 && rig.devices["beta"]?.callNames.count == 1)
        #expect(rig.scripts.values.allSatisfy { $0.enrollments().isEmpty })
        #expect(rig.scripts.values.allSatisfy { $0.responses().allSatisfy { $0["profile"] == nil } })
        #expect(rig.scripts.values.allSatisfy { callProfiles($0, "device_connectors.list").allSatisfy { $0 == nil } })
        await rig.stop()
    }

    @Test func aGatewayThatAdvertisesProfileScopeGetsOneSocketForEveryBot() async throws {
        let rig = try await fleetRig(profiles: ["default", "alpha", "beta"], refusesProfileHello: false, advertises: true)
        await serve(rig, profiles: [nil, "alpha", "beta"])
        let gateway = try #require(rig.gateways["shared"])
        let script = try #require(rig.scripts["shared"])
        #expect(await eventuallyHolds { script.enrollments().count == 2 })
        #expect(gateway.connectionCount == 1)
        await rig.stop()
    }

    @Test func theCapabilityIsProbedOnceAndRemembered() async throws {
        let rig = try await fleetRig(profiles: ["default", "alpha"], refusesProfileHello: true, advertises: false)
        await serve(rig, profiles: [nil, "alpha", nil, "alpha"])
        #expect(rig.probes.count == 1)
        await rig.stop()
    }

    @Test func anUnreachableGatewayDecidesNothingAndIsAskedAgain() async throws {
        let rig = try await fleetRig(profiles: ["default"], refusesProfileHello: false, advertises: nil)
        #expect(await rig.fleet.host(for: nil) == nil)
        #expect(await rig.fleet.host(for: nil) == nil)
        #expect(rig.probes.count == 2)
        await rig.stop()
    }
}
