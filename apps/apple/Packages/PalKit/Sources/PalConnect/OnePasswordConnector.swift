import Foundation
import Observation
import PalProtocol
import PalTransport

public struct OnePasswordStatus: Decodable, Sendable, Equatable {
    public struct Vault: Decodable, Sendable, Equatable {
        public var name: String
        public var items: Int?
    }

    public var connected: Bool
    public var cliInstalled: Bool
    public var needsReconnect: Bool
    public var vaults: [Vault]
    public var items: Int?
    public var readOnly: Bool

    enum CodingKeys: String, CodingKey {
        case connected, vaults, items
        case cliInstalled = "cli_installed"
        case needsReconnect = "needs_reconnect"
        case readOnly = "read_only"
    }
}

public enum OnePasswordAction: String, CaseIterable, Sendable {
    case signIn = "read"
    case commands
    case saving = "write"

    public var title: String {
        switch self {
        case .signIn: String(localized: "Web sign-in, 2-step codes", table: "OnePassword")
        case .commands: String(localized: "API keys in commands", table: "OnePassword")
        case .saving: String(localized: "Saving new accounts", table: "OnePassword")
        }
    }

    public var help: String? {
        guard self == .commands else { return nil }
        return String(localized: """
            Pal hides the key in the command’s results. The command holds the real key and could send it out.
            """, table: "OnePassword")
    }

    fileprivate var slug: String { self == .commands ? "onepassword_commands" : "onepassword" }

    fileprivate var group: String { self == .commands ? "read" : rawValue }
}

public enum OnePasswordMode: String, CaseIterable, Sendable {
    case automatic = "auto"
    case ask
    case off

    public var title: String {
        switch self {
        case .automatic: String(localized: "Automatic", table: "OnePassword")
        case .ask: String(localized: "Ask", table: "OnePassword")
        case .off: String(localized: "Off", table: "OnePassword")
        }
    }
}

public struct OnePasswordModes: Sendable, Equatable {
    public var signIn: OnePasswordMode
    public var saving: OnePasswordMode
    public var commands: OnePasswordMode?

    public subscript(action: OnePasswordAction) -> OnePasswordMode? {
        switch action {
        case .signIn: signIn
        case .commands: commands
        case .saving: saving
        }
    }

    fileprivate mutating func set(_ mode: OnePasswordMode, for action: OnePasswordAction) {
        switch action {
        case .signIn: signIn = mode
        case .commands: commands = mode
        case .saving: saving = mode
        }
    }
}

public enum OnePasswordFailure: Error, Sendable, Equatable {
    case rejectedToken
    case noVault
    case rateLimited
    case unreachable
    case missingCLI
    case notOwner
    case failed(GatewayFault?)

    public var fault: GatewayFault? {
        if case .failed(let fault) = self { fault } else { nil }
    }

    private static let reasons: [String: OnePasswordFailure] = [
        "INVALID_TOKEN": .rejectedToken, "NO_VAULT": .noVault, "RATE_LIMITED": .rateLimited,
        "CHECK_UNAVAILABLE": .unreachable, "NEEDS_SETUP": .missingCLI, "NOT_OWNER": .notOwner,
    ]

    init(_ error: GatewayTransportError, method: String) {
        guard case .rpc(let rpc) = error else {
            self = .failed(nil)
            return
        }
        self = rpc.data?["reason"]?.stringValue.flatMap { Self.reasons[$0] } ?? .failed(GatewayFault(rpc, method: method))
    }

    public var message: String {
        switch self {
        case .rejectedToken: String(localized: "1Password didn’t accept this token.", table: "OnePassword")
        case .noVault:
            String(localized: """
                This token can’t open any vault. Create a service account that has access to a vault, then paste its \
                token.
                """, table: "OnePassword")
        case .rateLimited: String(localized: "1Password is limiting requests right now. Try again later.", table: "OnePassword")
        case .unreachable: String(localized: "Couldn’t reach 1Password. Check the server’s connection and try again.", table: "OnePassword")
        case .missingCLI:
            String(localized: """
                Your Pal server needs the 1Password command line tool first. Install it on the server, then paste \
                the token again.
                """, table: "OnePassword")
        case .notOwner: String(localized: "Only the owner can set up 1Password.", table: "OnePassword")
        case .failed: String(localized: "Couldn’t load 1Password.", table: "OnePassword")
        }
    }

    public var detail: String? {
        guard self == .rejectedToken else { return nil }
        return String(localized: "It may be incomplete or deleted. Create a new token and paste it again.", table: "OnePassword")
    }
}

extension ConnectAppsService {
    public func onePasswordStatus() async throws -> OnePasswordStatus {
        try decodedStatus(await onePasswordCall("connectors.onepassword.status"))
    }

    public func connectOnePassword(token: SecretString) async throws -> OnePasswordStatus {
        try decodedStatus(await onePasswordCall("connectors.onepassword.connect", ["token": .string(token.reveal())]))
    }

    public func onePasswordModes() async throws -> OnePasswordModes {
        let reply = try await onePasswordCall("connectors.details", ["slug": .string(OnePasswordModel.slug)])
        var modes = try decodedModes(reply)
        modes.commands = try await onePasswordCommandsMode()
        return modes
    }

    public func setOnePasswordMode(
        _ mode: OnePasswordMode, for action: OnePasswordAction, keeping modes: OnePasswordModes
    ) async throws -> OnePasswordModes {
        let reply = try await onePasswordCall(
            "connectors.details.policy.set",
            ["slug": .string(action.slug), "group": .string(action.group), "mode": .string(mode.rawValue)]
        )
        if action == .commands {
            guard let commands = decodedMode(reply, "read") else { throw OnePasswordFailure.failed(nil) }
            var updated = modes
            updated.commands = commands
            return updated
        }
        var updated = try decodedModes(reply)
        updated.commands = modes.commands
        return updated
    }

    private func onePasswordCommandsMode() async throws -> OnePasswordMode? {
        let method = "connectors.details"
        do {
            return decodedMode(try await rawCall(method, ["slug": .string(OnePasswordAction.commands.slug)]), "read")
        } catch let error as GatewayTransportError {
            if case .rpc(let rpc) = error, rpc.data?["reason"]?.stringValue == "CONNECTOR_NOT_FOUND" { return nil }
            throw OnePasswordFailure(error, method: method)
        }
    }

    private func onePasswordCall(_ method: String, _ params: [String: JSONValue] = [:]) async throws -> JSONValue {
        do {
            return try await rawCall(method, params)
        } catch let error as GatewayTransportError {
            throw OnePasswordFailure(error, method: method)
        }
    }

    private func decodedStatus(_ reply: JSONValue) throws -> OnePasswordStatus {
        do { return try reply.decoded(as: OnePasswordStatus.self) } catch { throw OnePasswordFailure.failed(nil) }
    }

    private func decodedMode(_ reply: JSONValue, _ group: String) -> OnePasswordMode? {
        reply["policy"]?[group]?.stringValue.flatMap(OnePasswordMode.init(rawValue:))
    }

    private func decodedModes(_ reply: JSONValue) throws -> OnePasswordModes {
        guard let signIn = decodedMode(reply, "read"), let saving = decodedMode(reply, "write") else {
            throw OnePasswordFailure.failed(nil)
        }
        return OnePasswordModes(signIn: signIn, saving: saving)
    }
}

@MainActor
@Observable
public final class OnePasswordModel {
    public static let slug = "onepassword"

    public enum Step: Int, Sendable {
        case vault = 1
        case token = 2
    }

    public struct Setup: Sendable, Equatable {
        public var step: Step
        public var isChecking = false
        public var failure: OnePasswordFailure?
        public var reconnect = false
        public var cliMissing = false
    }

    public struct Connected: Sendable, Equatable {
        public var status: OnePasswordStatus
        public var modes: OnePasswordModes
    }

    public enum Phase: Sendable, Equatable {
        case loading
        case setup(Setup)
        case connected(Connected)
        case failed(OnePasswordFailure)
    }

    public private(set) var phase: Phase = .loading
    public private(set) var isSaving = false
    public private(set) var saveFailed = false

    @ObservationIgnored private let service: ConnectAppsService
    @ObservationIgnored private let changed: @MainActor () async -> Void
    @ObservationIgnored private var writes = 0

    public init(service: ConnectAppsService, changed: @escaping @MainActor () async -> Void) {
        self.service = service
        self.changed = changed
    }

    private var isChecking: Bool {
        if case .setup(let setup) = phase { setup.isChecking } else { false }
    }

    public func load() async {
        guard !isChecking, !isSaving else { return }
        if case .failed = phase { phase = .loading }
        let seen = writes
        do {
            let status = try await service.onePasswordStatus()
            var modes: OnePasswordModes?
            if status.connected, !status.needsReconnect { modes = try await service.onePasswordModes() }
            guard seen == writes else { return }
            adopt(status, modes: modes)
        } catch {
            guard seen == writes, phase == .loading else { return }
            phase = .failed(error as? OnePasswordFailure ?? .failed(nil))
        }
    }

    public func advance() {
        guard case .setup(var setup) = phase, setup.step == .vault else { return }
        setup.step = .token
        phase = .setup(setup)
    }

    @discardableResult
    public func check(_ token: SecretString) async -> Bool {
        guard case .setup(var setup) = phase, !setup.isChecking, !token.isEmpty else { return false }
        writes += 1
        setup.isChecking = true
        setup.failure = nil
        phase = .setup(setup)
        let status: OnePasswordStatus
        do {
            status = try await service.connectOnePassword(token: token)
        } catch {
            var failure = error as? OnePasswordFailure ?? .failed(nil)
            if case .failed = failure { failure = .unreachable }
            setup.isChecking = false
            setup.failure = failure
            phase = .setup(setup)
            return false
        }
        await changed()
        do {
            let modes = try await service.onePasswordModes()
            phase = .connected(Connected(status: status, modes: modes))
        } catch {
            phase = .failed(error as? OnePasswordFailure ?? .failed(nil))
        }
        return true
    }

    public func setMode(_ mode: OnePasswordMode, for action: OnePasswordAction) async {
        guard case .connected(var connected) = phase, !isSaving, let held = connected.modes[action], held != mode else { return }
        var previous = connected
        isSaving = true
        defer { isSaving = false }
        writes += 1
        saveFailed = false
        connected.modes.set(mode, for: action)
        phase = .connected(connected)
        do {
            connected.modes = try await service.setOnePasswordMode(mode, for: action, keeping: previous.modes)
            phase = .connected(connected)
        } catch {
            if let modes = try? await service.onePasswordModes() { previous.modes = modes }
            phase = .connected(previous)
            saveFailed = true
        }
    }

    private func adopt(_ status: OnePasswordStatus, modes: OnePasswordModes?) {
        if let modes {
            phase = .connected(Connected(status: status, modes: modes))
            return
        }
        var setup = Setup(step: .vault)
        if case .setup(let current) = phase { setup = current }
        setup.reconnect = status.needsReconnect
        setup.cliMissing = !status.cliInstalled
        if status.needsReconnect { setup.step = .token }
        phase = .setup(setup)
    }
}
