import Foundation
import PalProtocol
import PalTransport
import Synchronization
import Testing

@testable import Pal
@testable import PalChat

private let asker = "helper"
private let promptID = "cr-0123456789abcdef"

private func permissionRequest(service: String, connected: Bool) -> JSONValue {
    [
        "kind": "form", "prompt_id": .string(promptID), "execution_generation": 0, "form_kind": "permission",
        "title": "Juno wants to use an app", "purpose": "Needs the release notes.", "service": .string(service),
        "service_name": .string(service.capitalized), "fields": [], "connected": .bool(connected),
        "capabilities": ["Read messages"], "created_at": .double(1_800_000_000),
        "waiting": [["origin": "chat", "name": .null, "since": .double(1_800_000_000)]],
    ]
}

private final class ProfileDials: ChatConnector {
    private let base: ScriptedConnector
    private let asked = Mutex<[String]>([])
    private let replacement = Mutex<(@Sendable () async throws -> GatewayConnection)?>(nil)

    init(url: URL) {
        base = ScriptedConnector(url: url, requestTimeout: .seconds(2))
    }

    var profiles: [String] { asked.withLock { $0 } }

    func replaceProfileDial(_ dial: (@Sendable () async throws -> GatewayConnection)?) {
        replacement.withLock { $0 = dial }
    }

    func connect() async throws -> GatewayConnection { try await base.connect() }

    func connect(profile: String) async throws -> GatewayConnection {
        asked.withLock { $0.append(profile) }
        if let dial = replacement.withLock({ $0 }) { return try await dial() }
        return try await base.connect()
    }
}

@MainActor
private struct Rig {
    let script: BotScript
    let gateway: FakeGateway
    let dials: ProfileDials
    let hub: SessionHub
    let session: ChatSession
    let card: SecureFormCard
    let form: SecureFormModel

    static func start(service: String = "notion", connected: Bool = true, status: String = "allowed") async throws -> Rig {
        let script = BotScript()
        script.override("connectors.access.answer") { _ in .result(["status": .string(status)]) }
        let gateway = try await FakeGateway.start(script.handle)
        let dials = ProfileDials(url: gateway.url)
        let hub = SessionHub(profile: asker, connector: dials)
        let session = await hub.acquire()
        try await session.start()
        script.lastSequence.withLock { $0 = 2 }
        gateway.push(script.event("form.request", seq: 2, payload: permissionRequest(service: service, connected: connected)))
        var card: SecureFormCard?
        for _ in 0..<1000 where card == nil {
            card = await session.state.transcript.items.compactMap(\.secureFormCard).first
            if card == nil { try await Task.sleep(for: .milliseconds(10)) }
        }
        let found = try #require(card)
        return Rig(
            script: script, gateway: gateway, dials: dials, hub: hub, session: session, card: found,
            form: SecureFormModel(request: found.request)
        )
    }

    func tap(_ decision: ConnectorDecision, connect: @MainActor (String) -> Void = { _ in }) async {
        await form.decide(decision, answer: { try await session.answerPermission(card, decision: $0) }, connect: connect)
    }

    func onlyTheChatSocketRemains() async throws -> Bool {
        for _ in 0..<500 where gateway.liveConnectionCount != 1 { try await Task.sleep(for: .milliseconds(10)) }
        return gateway.liveConnectionCount == 1
    }

    func finish() async {
        await hub.release(session)
        gateway.stop()
    }
}

@Suite("Permission card answers", .serialized)
@MainActor
struct ConnectorPermissionAnswerTests {
    enum Breakage: String, CaseIterable, Sendable {
        case dialFails, unreachable, neverReady, resumeRefused, answerRefused, answerUnanswered
    }

    @Test(arguments: [(ConnectorDecision.allow, "allowed"), (ConnectorDecision.deny, "denied")])
    func aDecisionGoesOverASocketBoundToTheAskingBot(decision: ConnectorDecision, status: String) async throws {
        let rig = try await Rig.start(status: status)
        let resumes = rig.script.calls("session.resume").count
        await rig.tap(decision)
        #expect(rig.form.phase == (decision == .allow ? SecureFormPhase.allowed : .denied))
        #expect(rig.dials.profiles == [asker])
        #expect(rig.script.calls("session.resume").count == resumes + 1)
        let params = try #require(rig.script.calls("connectors.access.answer").first)
        #expect(params["session_id"]?.stringValue == "s1")
        #expect(params["prompt_id"]?.stringValue == promptID)
        #expect(params["decision"]?.stringValue == decision.rawValue)
        #expect(params.objectValue?.keys.sorted() == ["decision", "prompt_id", "session_id"])
        #expect(try await rig.onlyTheChatSocketRemains())
        await rig.finish()
    }

    @Test(arguments: Breakage.allCases)
    func aBrokenSecondConnectionLeavesTheCardAnswerable(breakage: Breakage) async throws {
        let rig = try await Rig.start()
        let refusal = FakeGateway.Reply.failure(RPCError(code: 4009, message: "refused"))
        switch breakage {
        case .dialFails:
            rig.dials.replaceProfileDial { throw URLError(.cannotConnectToHost) }
        case .unreachable:
            let gone = try await FakeGateway.start { _, _, _ in .silence }
            let url = gone.url
            gone.stop()
            rig.dials.replaceProfileDial { try await ScriptedConnector(url: url).connect() }
        case .neverReady:
            rig.gateway.setReadyDelay { $0 == 0 ? .zero : nil }
            let url = rig.gateway.url
            rig.dials.replaceProfileDial {
                try await GatewayConnection.dial(
                    url: url, ticket: "test-ticket", options: GatewayDialOptions(readyTimeout: .seconds(1), readyCeiling: .seconds(1))
                )
            }
        case .resumeRefused:
            rig.script.override("session.resume") { _ in refusal }
        case .answerRefused:
            rig.script.override("connectors.access.answer") { _ in refusal }
        case .answerUnanswered:
            rig.script.override("connectors.access.answer") { _ in .silence }
        }

        await rig.tap(.allow)

        guard case .error = rig.form.phase else {
            Issue.record("the card is not showing an error: \(rig.form.phase)")
            return await rig.finish()
        }
        #expect(rig.form.phase.acceptsInput)
        #expect(await rig.session.state.transcript.items.compactMap(\.secureFormCard).first?.isPending == true)
        #expect(try await rig.onlyTheChatSocketRemains())

        rig.dials.replaceProfileDial(nil)
        rig.gateway.setReadyDelay { _ in .zero }
        rig.script.override("session.resume") { [script = rig.script] _ in .result(script.snapshot) }
        rig.script.override("connectors.access.answer") { _ in .result(["status": "allowed"]) }
        await rig.tap(.allow)
        #expect(rig.form.phase == .allowed)
        await rig.finish()
    }

    @Test func connectAnsweredFromChatLandsOnThatAppsSetupSteps() async throws {
        let rig = try await Rig.start(service: "discord", connected: false, status: "not_connected")
        let router = AppRouter()
        await rig.tap(.allow) { router.openAppSetup(profile: asker, service: $0) }

        #expect(rig.form.phase == .editing)
        #expect(router.appsRequest.profile == asker)
        #expect(router.appsRequest.focus == "connector:discord")

        let apps = try setupRouteModel([setupRouteApp("discord", .botTokenStdio)])
        apps.land(on: router.appsRequest.focus, setup: router.appsRequest.setup)
        for _ in 0..<500 where apps.discordFlow == nil { try await Task.sleep(for: .milliseconds(10)) }
        #expect(apps.discordFlow?.app.id == "connector:discord")
        await rig.finish()
    }

    @Test func aSecondTapWhileSendingAnswersOnce() async throws {
        let rig = try await Rig.start()
        rig.script.override("connectors.access.answer") { _ in .delayed(.milliseconds(200), ["status": "allowed"]) }
        async let first: Void = rig.tap(.allow)
        async let second: Void = rig.tap(.deny)
        _ = await (first, second)
        #expect(rig.script.calls("connectors.access.answer").count == 1)
        await rig.finish()
    }
}
