import Foundation
import PalProtocol
import PalTransport

public enum ReportAccess {
    public enum Verdict: Sendable, Equatable {
        case available
        case notOwner
        case unsupported
        case unknown
    }

    public typealias Call = @Sendable (_ method: String, _ params: JSONValue) async throws -> JSONValue

    private static let byReason: [String: Verdict] = [
        "not_found": .available, "owner_only": .notOwner, "forbidden": .notOwner, "not_implemented": .unsupported,
    ]
    private static let byCode: [Int: Verdict] = [4403: .notOwner, -32601: .unsupported]

    public static func probe(call: Call) async -> Verdict {
        do {
            _ = try await call(ReportStatusPoll.method, ["report": 1])
            return .available
        } catch {
            return verdict(for: error)
        }
    }

    static func verdict(for error: any Error) -> Verdict {
        guard case GatewayTransportError.rpc(let refusal) = error else { return .unknown }
        if let reason = refusal.reasonCode, let verdict = byReason[reason] { return verdict }
        return byCode[refusal.code] ?? .unknown
    }
}

enum ReportStatusPoll {
    static let method = "diag.problem.status"
}
