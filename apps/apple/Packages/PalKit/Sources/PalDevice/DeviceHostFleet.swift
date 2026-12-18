import Foundation
import PalDiagnostics
import PalTransport

public actor DeviceHostFleet {
    public typealias Dial = @Sendable (String?) async throws -> GatewayConnection

    private enum Topology {
        case oneSocket
        case socketPerProfile
    }

    private let dial: Dial
    private let enroll: DeviceToolHost.Enroll
    private let supportsProfileScope: @Sendable () async -> Bool?
    private let timing: DeviceToolHostTiming
    private let diagnostics: Diagnostics
    private var topology: Topology?
    private var hosts: [String: DeviceToolHost] = [:]

    public init(
        dial: @escaping Dial,
        enroll: @escaping DeviceToolHost.Enroll,
        supportsProfileScope: @escaping @Sendable () async -> Bool?,
        timing: DeviceToolHostTiming = .standard,
        diagnostics: Diagnostics = .silent
    ) {
        self.dial = dial
        self.enroll = enroll
        self.supportsProfileScope = supportsProfileScope
        self.timing = timing
        self.diagnostics = diagnostics
    }

    public func host(for profile: String?) async -> DeviceToolHost? {
        if topology == nil {
            guard let supported = await supportsProfileScope() else { return nil }
            if topology == nil {
                topology = supported ? .oneSocket : .socketPerProfile
                let layout = supported ? "one socket for every bot" : "gateway predates profile scope, one socket per bot"
                diagnostics.info("device", "device host: \(layout)")
            }
        }
        let oneSocket = topology == .oneSocket
        let key = oneSocket ? "" : profile ?? ""
        if let existing = hosts[key] { return existing }
        let dial = dial
        let created = oneSocket
            ? DeviceToolHost(connect: { try await dial(nil) }, enroll: enroll, timing: timing, diagnostics: diagnostics)
            : DeviceToolHost(connect: { try await dial(profile) }, enroll: enroll, sendsProfile: false, timing: timing, diagnostics: diagnostics)
        hosts[key] = created
        return created
    }

    public func stop() async {
        let running = Array(hosts.values)
        hosts.removeAll()
        topology = nil
        for host in running { await host.stop() }
    }
}
