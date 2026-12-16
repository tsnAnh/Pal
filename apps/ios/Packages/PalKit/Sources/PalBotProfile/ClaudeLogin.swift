import Foundation
import PalProtocol
import PalTransport

public enum ClaudeLoginSource: Sendable, Equatable {
    case token
    case claudeCode
    case none

    init(wire: String?) {
        switch wire {
        case "token": self = .token
        case "cli": self = .claudeCode
        default: self = .none
        }
    }
}

public struct ClaudeLoginStatus: Sendable, Equatable {
    public let isLoggedIn: Bool
    public let plan: String
    public let source: ClaudeLoginSource
    public let isClaudeCodeInstalled: Bool

    init?(_ value: JSONValue) {
        guard let loggedIn = value["logged_in"]?.boolValue else { return nil }
        isLoggedIn = loggedIn
        plan = value["plan"]?.stringValue?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        source = ClaudeLoginSource(wire: value["source"]?.stringValue)
        isClaudeCodeInstalled = value["cli_available"]?.boolValue ?? false
    }

    public var planName: String? {
        plan.isEmpty ? nil : plan.prefix(1).uppercased() + plan.dropFirst()
    }

    public var canRemove: Bool { source == .token }
}

public enum ClaudeLoginFailure: Error, Sendable, Equatable {
    case notAToken
    case rejected
    case claudeCodeMissing
    case ownerOnly
    case unsupported
    case unavailable
    case faulted(GatewayFault)

    public var fault: GatewayFault? {
        if case .faulted(let fault) = self { return fault }
        return nil
    }

    static func classify(_ error: any Error, method: String) -> ClaudeLoginFailure {
        if let failure = error as? ClaudeLoginFailure { return failure }
        guard case GatewayTransportError.rpc(let rpc) = error else { return .unavailable }
        switch rpc.code {
        case 4101: return .notAToken
        case 4102: return .rejected
        case 4104: return .claudeCodeMissing
        case 4403: return .ownerOnly
        case -32601: return .unsupported
        default: return .faulted(GatewayFault(rpc, method: method))
        }
    }
}

public struct ClaudeLoginClient: Sendable {
    private let gateway: BotsGateway

    public init(gateway: BotsGateway) {
        self.gateway = gateway
    }

    public func status() async throws -> ClaudeLoginStatus {
        try await perform("claude_login.status")
    }

    public func setToken(_ token: SecretString) async throws -> ClaudeLoginStatus {
        try await perform("claude_login.set_token", ["token": .string(token.reveal())])
    }

    public func clear() async throws -> ClaudeLoginStatus {
        try await perform("claude_login.clear")
    }

    private func perform(_ method: String, _ params: [String: JSONValue] = [:]) async throws -> ClaudeLoginStatus {
        let result: JSONValue
        do {
            result = try await gateway.call(method, params)
        } catch is CancellationError {
            throw CancellationError()
        } catch {
            throw ClaudeLoginFailure.classify(error, method: method)
        }
        guard let status = ClaudeLoginStatus(result) else { throw ClaudeLoginFailure.unavailable }
        return status
    }
}
