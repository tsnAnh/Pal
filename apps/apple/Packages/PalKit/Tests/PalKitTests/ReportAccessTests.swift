import Foundation
import PalProtocol
import PalTransport
import Synchronization
import Testing

@testable import PalReport

struct ReportAccessTests {
    private struct Scenario {
        let name: String
        let expected: ReportAccess.Verdict
        let reply: @Sendable () async throws -> JSONValue

        init(_ name: String, _ expected: ReportAccess.Verdict, _ reply: @escaping @Sendable () async throws -> JSONValue) {
            self.name = name
            self.expected = expected
            self.reply = reply
        }
    }

    @Test func theVerdictFollowsTheServerAnswer() async {
        let table: [Scenario] = [
            Scenario("found", .available, { ["report": 1, "state": "received"] }),
            Scenario("not found", .available, { throw GatewayTransportError.rpc(RPCError(code: 4404, message: "x", data: ["reason": "not_found"])) }),
            Scenario("owner only", .notOwner, { throw GatewayTransportError.rpc(RPCError(code: 4403, message: "x", data: ["reason": "owner_only"])) }),
            Scenario("forbidden", .notOwner, { throw GatewayTransportError.rpc(RPCError(code: 4403, message: "x", data: ["reason": "forbidden"])) }),
            Scenario("owner only by code", .notOwner, { throw GatewayTransportError.rpc(RPCError(code: 4403, message: "x")) }),
            Scenario("method missing", .unsupported, { throw GatewayTransportError.rpc(RPCError(code: -32601, message: "x")) }),
            Scenario("not implemented", .unsupported, {
                 throw GatewayTransportError.rpc(RPCError(code: 5000, message: "x", data: ["reason": "not_implemented"]))
            }),
            Scenario("other chat 4404", .unknown, {
                 throw GatewayTransportError.rpc(RPCError(code: 4404, message: "x", data: ["reason": "provider_unknown"]))
            }),
            Scenario("server broke", .unknown, { throw GatewayTransportError.rpc(RPCError(code: 5001, message: "x", data: ["reason": "internal"])) }),
            Scenario("closed", .unknown, { throw GatewayTransportError.closed(.lost) }),
            Scenario("timed out", .unknown, { throw GatewayTransportError.timedOut }),
            Scenario("foreign error", .unknown, { throw URLError(.notConnectedToInternet) }),
        ]
        for scenario in table {
            let verdict = await ReportAccess.probe { _, _ in try await scenario.reply() }
            #expect(verdict == scenario.expected, Comment(rawValue: scenario.name))
        }
    }

    @Test func theProbeAsksForReportNumberOneThroughTheStatusMethod() async {
        let seen = Mutex<(method: String, params: JSONValue)>(("", .null))
        _ = await ReportAccess.probe { method, params in
            seen.withLock { $0 = (method, params) }
            return ["report": 1]
        }
        #expect(seen.withLock { $0.method } == "diag.problem.status")
        #expect(seen.withLock { $0.params } == ["report": 1])
    }
}
