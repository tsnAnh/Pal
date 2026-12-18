import Foundation
import PalREST

public struct SignInOption: Sendable, Equatable, Identifiable {
    public let id: String

    public init(id: String) {
        self.id = id
    }
}

public enum SignInDiscovery: Sendable, Equatable {
    case unknown
    case checking
    case ready(SignInOption)
    case unreachable
    case noMethods
}

struct ProviderEntry: Decodable, Sendable {
    var name: String
    var supportsPassword: Bool?
    var supportsPasswordChange: Bool?

    enum CodingKeys: String, CodingKey {
        case name
        case supportsPassword = "supports_password"
        case supportsPasswordChange = "supports_password_change"
    }
}

struct ProviderList: Decodable, Sendable {
    var providers: [ProviderEntry]

    func allowsPasswordChange(for provider: String) -> Bool {
        providers.contains { entry in
            entry.name.trimmingCharacters(in: .whitespacesAndNewlines) == provider
                && entry.supportsPassword == true
                && entry.supportsPasswordChange == true
        }
    }
}

extension NativeSignIn {

    public func discoverOptions(baseURL: GatewayBaseURL) async -> SignInDiscovery {
        let client = RESTClient(baseURL: baseURL, transport: transport, diagnostics: diagnostics)
        guard let list = try? await client.get("/api/auth/providers", as: ProviderList.self) else { return .unreachable }
        let account = list.providers.lazy
            .filter { $0.supportsPassword == true }
            .map { $0.name.trimmingCharacters(in: .whitespacesAndNewlines) }
            .first { !$0.isEmpty }
        return account.map { .ready(SignInOption(id: $0)) } ?? .noMethods
    }
}
