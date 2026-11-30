import Foundation
import PalAuth
import PalBotProfile
import PalClient
import PalConnect
import PalProtocol
import PalREST
import PalTransport
import Synchronization
import Testing

private func wireStatus(_ state: String?, errorCode: String? = nil, configured: Bool = true) throws -> SlackStatus {
    var object: [String: JSONValue] = ["enabled": .bool(configured), "configured": .bool(configured), "gateway_running": true]
    if let state { object["state"] = .string(state) }
    if let errorCode { object["error_code"] = .string(errorCode) }
    return SlackStatus(try JSONValue.object(object).decoded(as: SlackStatusWire.self))
}

private func page(_ status: SlackStatus) throws -> SlackConnectedPage {
    SlackConnectedPage(displayName: "Manifest Bot", state: try #require(status.live), detail: status.detail)
}

@Suite("Slack connected page")
struct SlackConnectedPageTests {
    @Test func aLiveAdapterSaysTheBotIsInSlackAndOffersNoReconnect() throws {
        let connected = try page(wireStatus("connected"))
        #expect(connected.state == .online)
        #expect(connected.title == "Manifest Bot is in Slack")
        #expect(connected.sentence == "Connected. You can DM or @mention Manifest Bot in Slack.")
        #expect(connected.problem == nil)
        #expect(!connected.offersReconnect)
    }

    @Test(arguments: [
        ("connecting", nil, ChatAdapterState.connecting), ("retrying", nil, .connecting), ("fatal", nil, .connecting),
        ("gateway_stopped", nil, .notStarted), ("pending_restart", nil, .notStarted),
        ("disconnected", nil, .failed), ("paused", nil, .failed), ("startup_failed", nil, .failed),
        ("fatal", "invalid_auth", .failed), ("retrying", "missing_scope", .failed),
    ])
    func everyStateThatIsNotOnlineSaysSoAndOffersReconnect(wire: String, errorCode: String?, state: ChatAdapterState) throws {
        let shown = try page(wireStatus(wire, errorCode: errorCode))
        #expect(shown.state == state)
        #expect(shown.offersReconnect)
        #expect(!shown.sentence.isEmpty)
        #expect(!shown.sentence.contains("_"))
        #expect(shown.title != "Manifest Bot is in Slack")
    }

    @Test func aFailureShowsTheGatewaysPlainReasonUnderAReconnectButton() throws {
        let shown = try page(wireStatus("fatal", errorCode: "invalid_auth"))
        let problem = try #require(shown.problem)
        #expect(problem.title == "Manifest Bot is not connected to Slack")
        #expect(problem.reason == "Slack didn't accept a token. Check the bot token and the app token, then update them.")
        #expect(problem.actionTitle == "Reconnect")
    }

    @Test func aFailureWithNoReasonStillSaysSomethingPlain() {
        for detail in [nil, ""] {
            let shown = SlackConnectedPage(displayName: "Pal", state: .failed, detail: detail)
            #expect(shown.sentence == "Slack didn't start for Pal. Reconnect to try again.")
        }
    }

    @Test func aBotWithNoSlackHasNoConnectedPage() throws {
        #expect(try wireStatus("not_configured", configured: false).live == nil)
        #expect(try wireStatus("disabled").live == nil)
    }

    @Test func theDashedStepIsExplainedInWords() throws {
        let plan = SlackSetupPlan(displayName: "Pal", provider: nil, state: nil)
        let engine = try #require(StepFlowEngine(flowID: SlackSetupPlan.flowID, steps: plan.steps))
        #expect(engine.automaticStepsNote == "Dashed: Pal does step 2 for you.")
        let manual = try #require(StepFlowEngine(flowID: "manual", steps: plan.steps.filter { !$0.isAutomatic }))
        #expect(manual.automaticStepsNote == nil)
    }
}

private actor InstallRecord: ChatInstallClient {
    private let installed: Bool
    private let statusError: ChatInstallClientError?
    private let revokeError: ChatInstallClientError?
    private(set) var revoked: [ChatInstallScope] = []

    init(installed: Bool, statusError: ChatInstallClientError? = nil, revokeError: ChatInstallClientError? = nil) {
        self.installed = installed
        self.statusError = statusError
        self.revokeError = revokeError
    }

    func status(_ scope: ChatInstallScope) throws -> ChatInstallStatusResult {
        if let statusError { throw statusError }
        let installation: Any = installed ? [
            "id": "I1", "provider_id": "slack", "bot": "a", "workspace_id": "T1", "workspace_name": "Acme", "status": "active",
            "created_at": 1.0, "updated_at": 1.0, "vault_item_ids": [String](),
        ] as [String: Any] : NSNull()
        let state: [String: Any] = [
            "bot": "a", "provider_id": "slack", "workspace": "T1", "step": "ready", "revision": 4, "app_id": NSNull(),
            "installation_id": NSNull(), "manual_steps_done": [String](), "resume_step": NSNull(),
            "next_action": ["kind": "none", "action_id": "none", "link": NSNull(), "copy_text": NSNull()],
            "fallback_action": NSNull(), "error": NSNull(), "updated_at": 0,
        ]
        let data = try JSONSerialization.data(withJSONObject: ["state": state, "installation": installation])
        return try JSONDecoder().decode(ChatInstallStatusResult.self, from: data)
    }

    func revoke(_ scope: ChatInstallScope) throws {
        if let revokeError { throw revokeError }
        revoked.append(scope)
    }

    func providers() -> [ChatCapabilitiesWire] { [] }
    func begin(_ scope: ChatInstallScope) {}
    func advance(_ scope: ChatInstallScope, _ advance: ChatInstallAdvance) {}
    func spaces(_ scope: ChatInstallScope) -> [ChatSpaceRefWire] { [] }
    func join(_ scope: ChatInstallScope, spaceId: String) throws -> ChatSpaceJoinResult { throw ChatInstallClientError.unsupported }
    func bindings(_ scope: ChatInstallScope) -> [ChatBindingWire] { [] }
    func reconnect(_ scope: ChatInstallScope) throws -> ChatInstallStatusResult { throw ChatInstallClientError.unsupported }
    func updateIdentity(_ scope: ChatInstallScope) throws -> ChatIdentityUpdateResult { throw ChatInstallClientError.unsupported }
    func setIcon(_ scope: ChatInstallScope, png: Data) {}
    func storeSecret(label: String, value: String) throws -> String { throw ChatInstallClientError.unsupported }
}

@Suite("Slack disconnect")
struct SlackDisconnectTests {
    private func bots() -> ScriptedBots {
        let bots = ScriptedBots()
        bots.script(
            "messaging.slack.disconnect",
            ["enabled": false, "configured": false, "gateway_running": true, "state": "disabled"]
        )
        return bots
    }

    @Test func aGuidedInstallIsRevokedSoSetupStartsAgain() async throws {
        let bots = bots()
        let record = InstallRecord(installed: true)
        let status = try await SlackService(gateway: bots.gateway).remove(profile: "a", installs: record)
        #expect(status.connection == .notConnected)
        #expect(await record.revoked == [ChatInstallScope(provider: "slack", workspace: "T1")])
        #expect(bots.calls.isEmpty)
    }

    @Test(arguments: [nil, ChatInstallClientError.unsupported])
    func aBotWithOnlyTokensHasThemRemoved(statusError: ChatInstallClientError?) async throws {
        let bots = bots()
        let record = InstallRecord(installed: false, statusError: statusError)
        let status = try await SlackService(gateway: bots.gateway).remove(profile: "a", installs: record)
        #expect(status.connection == .notConnected)
        #expect(await record.revoked.isEmpty)
        #expect(bots.calls.map(\.method) == ["messaging.slack.disconnect"])
        #expect(bots.calls.first?.params["profile"] == "a")
    }

    @Test func anInstallThatCannotBeReadOrRevokedIsNotHalfRemoved() async {
        for record in [
            InstallRecord(installed: true, revokeError: .offline),
            InstallRecord(installed: true, statusError: .offline),
        ] {
            let bots = bots()
            await #expect(throws: ChatInstallClientError.offline) {
                _ = try await SlackService(gateway: bots.gateway).remove(profile: "a", installs: record)
            }
            #expect(bots.calls.isEmpty)
        }
    }
}

private final class ReloadTransport: HTTPTransport {
    private let log = Mutex<[URLRequest]>([])
    private let reply: String
    private let status: Int

    init(reply: String, status: Int = 200) {
        self.reply = reply
        self.status = status
    }

    var requests: [URLRequest] { log.withLock { $0 } }

    func send(_ request: URLRequest) async throws -> HTTPResult {
        log.withLock { $0.append(request) }
        let response = HTTPURLResponse(url: request.url!, statusCode: status, httpVersion: nil, headerFields: nil)!
        return HTTPResult(data: Data(reply.utf8), response: response)
    }
}

@Suite("Slack reconnect")
struct SlackReconnectTests {
    private func client(_ transport: ReloadTransport) throws -> PalClient {
        let base = try GatewayBaseURL(validating: "http://127.0.0.1:9")
        let tokens = TokenSet(accessToken: "access-token-1", refreshToken: "refresh-token-1", expiresAt: Date().addingTimeInterval(3600))
        let auth = try AuthSession(store: InMemoryCredentialStore(StoredCredentials(baseURL: base, tokens: tokens)), transport: transport)
        return PalClient(auth: auth, transport: transport)
    }

    @Test(arguments: [true, false])
    func reconnectRebuildsOnlyThatBotsPlatformAndWritesNothing(hotServed: Bool) async throws {
        let transport = ReloadTransport(reply: #"{"ok":true,"platform":"slack","hot_served":\#(hotServed)}"#)
        #expect(try await client(transport).reloadMessagingPlatform("slack", profile: "a") == hotServed)
        let request = try #require(transport.requests.first)
        #expect(transport.requests.count == 1)
        #expect(request.httpMethod == "PUT")
        #expect(request.url?.path == "/api/messaging/platforms/slack")
        #expect(request.url?.query == "profile=a")
        #expect(request.value(forHTTPHeaderField: "Authorization") == "Bearer access-token-1")
        #expect(request.httpBody == Data("{}".utf8))
    }

    @Test func aRefusedReloadIsAnError() async throws {
        let transport = ReloadTransport(reply: #"{"detail":"nope"}"#, status: 500)
        await #expect(throws: RESTError.self) {
            _ = try await client(transport).reloadMessagingPlatform("slack", profile: "a")
        }
    }
}
