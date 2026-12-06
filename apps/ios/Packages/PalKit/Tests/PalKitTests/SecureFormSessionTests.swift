import Foundation
@testable import PalChat
import PalProtocol
import PalTransport
import Testing

@Suite("Secure form in a chat session", .serialized)
struct SecureFormSessionTests {
    private let canary = "CANARY-vault-3b9a"

    private struct Rig {
        let script: BotScript
        let gateway: FakeGateway
        let hub: SessionHub
        let session: ChatSession

        func cards() async -> [SecureFormCard] {
            await session.state.transcript.items.compactMap(\.secureFormCard)
        }

        func rowCards() async -> [SecureFormCard] {
            await session.timelineSnapshot.rows.compactMap(\.item.secureFormCard)
        }

        func finish() async {
            await hub.release(session)
            gateway.stop()
        }
    }

    private func rig(configure: (BotScript) -> Void = { _ in }) async throws -> Rig {
        let script = BotScript()
        script.override("form.submit") { _ in .result(["status": "submitted", "handles": ["key": "vault-1"]]) }
        script.override("form.cancel") { _ in .result(["status": "cancelled"]) }
        configure(script)
        let gateway = try await FakeGateway.start(script.handle)
        let hub = SessionHub(profile: "bot", connector: ScriptedConnector(url: gateway.url))
        let session = await hub.acquire()
        try await session.start()
        return Rig(script: script, gateway: gateway, hub: hub, session: session)
    }

    @Test func submitSendsTheValuesAndNothingElseAndTheRecordHoldsNoValue() async throws {
        let rig = try await rig()
        rig.gateway.push(rig.script.event("form.request", seq: 2, payload: SecureFormFixture.requestPayload()))
        try await waitUntil("the form", timeout: .seconds(10)) { await rig.rowCards().count == 1 }
        let card = try #require(await rig.cards().first)
        let status = try await rig.session.submitSecureForm(card, values: ["key": SecretString(canary)])
        #expect(status == .submitted)
        let calls = rig.script.calls("form.submit")
        #expect(calls.count == 1)
        let params = try #require(calls.first)
        #expect(keySet(params) == ["session_id", "execution_generation", "prompt_id", "values", "profile"])
        #expect(params["session_id"]?.stringValue == "s1")
        #expect(params["execution_generation"]?.intValue == 1)
        #expect(params["prompt_id"]?.stringValue == "f1")
        #expect(params["values"]?["key"]?.stringValue == canary)
        rig.gateway.push(rig.script.event("form.settled", seq: 3, payload: ["prompt_id": "f1", "execution_generation": 1, "status": "submitted"]))
        try await waitUntil("the record", timeout: .seconds(10)) { await rig.rowCards().first?.outcome == .submitted }
        let record = try #require(await rig.rowCards().first?.record)
        #expect(record.entries.map(\.provided) == [true])
        #expect(!"\(record)".contains(canary))
        await rig.finish()
    }

    @Test func cancelSendsTheThreeKeysAndReportsTheStatus() async throws {
        let rig = try await rig()
        rig.gateway.push(rig.script.event("form.request", seq: 2, payload: SecureFormFixture.requestPayload()))
        try await waitUntil("the form", timeout: .seconds(10)) { await rig.cards().count == 1 }
        let card = try #require(await rig.cards().first)
        let status = try await rig.session.cancelSecureForm(card)
        #expect(status == .cancelled)
        let params = try #require(rig.script.calls("form.cancel").first)
        #expect(keySet(params) == ["session_id", "execution_generation", "prompt_id", "profile"])
        await rig.finish()
    }

    @Test func aRefusedSubmitIsReportedAsFailedSoTheCardCanRetry() async throws {
        let rig = try await rig { script in
            script.override("form.submit") { _ in .result(["status": "failed"]) }
        }
        rig.gateway.push(rig.script.event("form.request", seq: 2, payload: SecureFormFixture.requestPayload()))
        try await waitUntil("the form", timeout: .seconds(10)) { await rig.cards().count == 1 }
        let card = try #require(await rig.cards().first)
        let status = try await rig.session.submitSecureForm(card, values: ["key": SecretString(canary)])
        #expect(status == .failed)
        #expect(await rig.cards().first?.isPending == true)
        await rig.finish()
    }
}
