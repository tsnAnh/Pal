import Foundation
import PalAuth
import PalClient
import PalDiagnostics
import PalProtocol
import PalREST
import PalTransport
import Testing

private struct QuietTicketTransport: HTTPTransport {
    func send(_ request: URLRequest) async throws -> HTTPResult {
        let body = Data(#"{"ticket":"quiet-test-ticket","ttl_seconds":60}"#.utf8)
        let response = HTTPURLResponse(url: request.url!, statusCode: 200, httpVersion: nil, headerFields: nil)!
        return HTTPResult(data: body, response: response)
    }
}

struct QuietCallTests {
    private func session(_ faults: FaultStore) async throws -> (PalClient, FakeGateway) {
        let fake = try await FakeGateway.start { method, _, _ in
            switch method {
            case "runtime.describe": .result(["instance_id": "i1", "profile_id": "p1", "authority_epoch": 1, "capabilities": []])
            case "diag.problem.status": .failure(RPCError(code: 4403, message: "Owner only", data: ["reason": "owner_only"]))
            default: .result([:])
            }
        }
        let port = try #require(fake.url.port)
        let base = try GatewayBaseURL(validating: "http://127.0.0.1:\(port)")
        let tokens = TokenSet(accessToken: "access-token-1", refreshToken: "refresh-token-1", expiresAt: Date().addingTimeInterval(3600))
        let auth = try AuthSession(store: InMemoryCredentialStore(StoredCredentials(baseURL: base, tokens: tokens)), transport: QuietTicketTransport())
        let client = PalClient(
            auth: auth, transport: QuietTicketTransport(), dialOptions: GatewayDialOptions(faults: faults),
            dialPolicy: DialPolicy(base: .milliseconds(60), ceiling: .milliseconds(400))
        )
        return (client, fake)
    }

    private func scratchFaults() -> FaultStore {
        FaultStore(fileURL: FileManager.default.temporaryDirectory.appendingPathComponent("quiet-faults-\(UUID().uuidString).json"))
    }

    @Test func aRefusedCallMadeQuietlyAddsNoFaultToTheLedger() async throws {
        let faults = scratchFaults()
        let (client, fake) = try await session(faults)
        await #expect(throws: GatewayTransportError.self) {
            _ = try await client.call("diag.problem.status", params: ["report": 1], recordingFaults: false)
        }
        #expect(await faults.records().isEmpty)
        await client.shutdown()
        fake.stop()
    }

    @Test func theSameCallRecordsItsFaultByDefault() async throws {
        let faults = scratchFaults()
        let (client, fake) = try await session(faults)
        await #expect(throws: GatewayTransportError.self) {
            _ = try await client.call("diag.problem.status", params: ["report": 1])
        }
        #expect(await faults.records().count == 1)
        await client.shutdown()
        fake.stop()
    }
}
