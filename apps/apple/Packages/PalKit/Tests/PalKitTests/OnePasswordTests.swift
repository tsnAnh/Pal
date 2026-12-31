import Foundation
import PalProtocol
import PalTransport
import Synchronization
import Testing

@testable import PalConnect

private let goodToken = "ops_made-up-good-token"
private let badToken = "ops_made-up-bad-token"

private func statusReply(connected: Bool = true, needsReconnect: Bool = false, cli: Bool = true, readOnly: Bool = false) -> JSONValue {
    [
        "connected": .bool(connected), "cli_installed": .bool(cli), "needs_reconnect": .bool(needsReconnect),
        "vaults": connected ? [["name": "Family", "items": 3], ["name": "Pal", "items": 0]] : [],
        "items": connected ? 3 : .null, "saves_to": readOnly || !connected ? .null : "Pal", "read_only": .bool(readOnly), "message": .null,
    ]
}

private func policyReply(_ read: String, _ write: String) -> JSONValue {
    ["policy": ["read": .string(read), "write": .string(write)]]
}

private func refusal(_ reason: String) -> GatewayTransportError {
    .rpc(RPCError(code: 4000, message: "refused", data: ["reason": .string(reason)]))
}

@MainActor
private final class Reloads {
    var count = 0
}

private final class Server: Sendable {
    let connected = Mutex(false)

    func rpc(connect: CustomRPC.Reply? = nil, set: CustomRPC.Reply? = nil, read: String = "auto", write: String = "auto") -> CustomRPC {
        let check: CustomRPC.Reply = { [self] params in
            guard params["token"]?.stringValue == goodToken else { throw refusal("INVALID_TOKEN") }
            connected.withLock { $0 = true }
            return statusReply()
        }
        let change: CustomRPC.Reply = { params in
            let mode = params["mode"]?.stringValue ?? ""
            return params["group"] == "read" ? policyReply(mode, write) : policyReply(read, mode)
        }
        var replies: [String: CustomRPC.Reply] = [
            "connectors.onepassword.status": { [self] _ in statusReply(connected: connected.withLock { $0 }) },
            "connectors.details": { _ in policyReply(read, write) },
        ]
        replies["connectors.onepassword.connect"] = check
        if let connect { replies["connectors.onepassword.connect"] = connect }
        replies["connectors.details.policy.set"] = change
        if let set { replies["connectors.details.policy.set"] = set }
        return CustomRPC(replies)
    }
}

@MainActor
private func onePasswordModel(_ rpc: CustomRPC, changed: @escaping @MainActor () async -> Void = {}) -> OnePasswordModel {
    OnePasswordModel(service: customService(rpc, profile: "work"), changed: changed)
}

private func setup(_ phase: OnePasswordModel.Phase) throws -> OnePasswordModel.Setup {
    guard case .setup(let setup) = phase else { throw ConnectAppsError.failed }
    return setup
}

private func connected(_ phase: OnePasswordModel.Phase) throws -> OnePasswordModel.Connected {
    guard case .connected(let connected) = phase else { throw ConnectAppsError.failed }
    return connected
}

@Suite("1Password connector")
@MainActor
struct OnePasswordTests {
    private func catalogApp(status: String) throws -> ConnectApp {
        let row: JSONValue = [
            "slug": "onepassword", "name": "1Password", "method": "service_account", "status": .string(status), "verified": true,
            "setup_guide": ["steps": [["id": "service_account", "kind": "open_page", "title": "Create a service account"]]],
        ]
        let entry = try row.decoded(as: PalCatalogEntry.self)
        return try #require(ConnectCatalog.make(catalog: [entry], mcp: []).apps.first)
    }

    @Test func theCatalogRowConnectsOnItsOwnScreenNotTheGenericSetupGuide() throws {
        let app = try catalogApp(status: "not_connected")
        #expect(app.isOnePassword)
        #expect(app.opensDetails)
        #expect(app.setupGuideEntry == nil)
        #expect(ConnectRowState.resolve(ConnectRowInput(app: app)) == .connect)
    }

    @Test func aWrongTokenStaysOnTheTokenStepAndTheRightOneConnects() async throws {
        let rpc = Server().rpc()
        let reloads = Reloads()
        let model = onePasswordModel(rpc) { reloads.count += 1 }
        await model.load()
        #expect(try setup(model.phase).step == .vault)
        model.advance()
        #expect(await model.check(SecretString(badToken)) == false)
        let refused = try setup(model.phase)
        #expect(refused.step == .token && refused.failure == .rejectedToken && !refused.isChecking)
        #expect(!"\(model.phase)".contains(badToken))
        await model.load()
        #expect(try setup(model.phase) == refused)
        #expect(reloads.count == 0)
        #expect(await model.check(SecretString(goodToken)))
        let done = try connected(model.phase)
        #expect(done.status.vaults.map(\.name) == ["Family", "Pal"])
        #expect(done.status.items == 3)
        #expect(done.modes == OnePasswordModes(signIn: .automatic, saving: .automatic))
        #expect(reloads.count == 1)
        #expect(!"\(model.phase)".contains(goodToken))
        #expect(rpc.params("connectors.onepassword.connect").last == ["token": .string(goodToken), "profile": "work"])
    }

    @Test(arguments: [
        ("INVALID_TOKEN", OnePasswordFailure.rejectedToken), ("NO_VAULT", .noVault), ("RATE_LIMITED", .rateLimited),
        ("CHECK_UNAVAILABLE", .unreachable), ("NEEDS_SETUP", .missingCLI), ("NOT_OWNER", .notOwner), ("SOMETHING_NEW", .unreachable),
    ])
    func everyRefusalOfACheckIsNamed(reason: String, expected: OnePasswordFailure) async throws {
        let model = onePasswordModel(Server().rpc(connect: { _ in throw refusal(reason) }))
        await model.load()
        model.advance()
        await model.check(SecretString(goodToken))
        #expect(try setup(model.phase).failure == expected)
    }

    @Test func someoneWhoIsNotTheOwnerSeesWhyNothingLoads() async {
        let model = onePasswordModel(CustomRPC(["connectors.onepassword.status": { _ in throw refusal("NOT_OWNER") }]))
        await model.load()
        #expect(model.phase == .failed(.notOwner))
    }

    @Test func aRejectedSavedTokenAsksForANewOne() async throws {
        let model = onePasswordModel(CustomRPC(["connectors.onepassword.status": { _ in statusReply(needsReconnect: true) }]))
        await model.load()
        let shown = try setup(model.phase)
        #expect(shown.step == .token && shown.reconnect)
    }

    @Test func aServerWithoutTheCommandLineToolSaysSoBeforeTheCheck() async throws {
        let model = onePasswordModel(CustomRPC(["connectors.onepassword.status": { _ in statusReply(connected: false, cli: false) }]))
        await model.load()
        #expect(try setup(model.phase).cliMissing)
    }

    @Test func savingMayRunWithoutAskingAndAChangeIsSent() async throws {
        let server = Server()
        server.connected.withLock { $0 = true }
        let rpc = server.rpc()
        let model = onePasswordModel(rpc)
        await model.load()
        #expect(try connected(model.phase).modes.saving == .automatic)
        await model.setMode(.off, for: .saving)
        await model.setMode(.automatic, for: .saving)
        #expect(try connected(model.phase).modes.saving == .automatic)
        #expect(rpc.params("connectors.details.policy.set").last == ["slug": "onepassword", "group": "write", "mode": "auto", "profile": "work"])
        #expect(!model.saveFailed)
    }

    @Test func aRefusedChangeGoesBackAndSaysSo() async throws {
        let server = Server()
        server.connected.withLock { $0 = true }
        let model = onePasswordModel(server.rpc(set: { _ in throw refusal("INVALID_POLICY") }, read: "ask"))
        await model.load()
        await model.setMode(.off, for: .signIn)
        #expect(try connected(model.phase).modes.signIn == .ask)
        #expect(model.saveFailed)
    }

    @Test func disconnectingRemovesTheOnePasswordConnection() async throws {
        let rpc = CustomRPC(["connectors.onepassword.disconnect": { _ in ["removed": true] }])
        try await customService(rpc).disconnect(try catalogApp(status: "connected"))
        #expect(rpc.methods() == ["connectors.onepassword.disconnect"])
    }
}
