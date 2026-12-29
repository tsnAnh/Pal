import Foundation
@testable import PalChat
import PalConnect
import PalProtocol
import PalTransport
import Testing

@Suite("Connector access", .serialized)
struct ConnectorAccessTests {
    @Test func theAnswerSubscribesOnItsOwnSocketAndSendsNoProfile() async throws {
        let script = BotScript()
        script.override("connectors.access.answer") { _ in .result(["status": "allowed"]) }
        let gateway = try await FakeGateway.start(script.handle)
        let hub = SessionHub(profile: "bot", connector: ScriptedConnector(url: gateway.url))
        let session = await hub.acquire()
        try await session.start()
        let card: JSONValue = [
            "kind": "form", "prompt_id": "cr-1", "execution_generation": 0, "form_kind": "permission",
            "title": "Juno wants to use Notion", "purpose": "Needs the notes.", "service": "notion", "service_name": "Notion",
            "fields": [], "connected": true, "capabilities": [], "created_at": 1_800_000_000.5, "waiting": [],
        ]
        gateway.push(script.event("form.request", seq: 2, payload: card))
        try await waitUntil("the card", timeout: .seconds(10)) { await session.state.transcript.items.compactMap(\.secureFormCard).count == 1 }
        let shown = try #require(await session.state.transcript.items.compactMap(\.secureFormCard).first)
        let resumes = script.count("session.resume")
        #expect(try await session.answerPermission(shown, decision: .allow) == .allowed)
        #expect(script.count("session.resume") == resumes + 1)
        let params = try #require(script.calls("connectors.access.answer").first)
        #expect(params == ["session_id": "s1", "prompt_id": "cr-1", "decision": "allow"])
        await hub.release(session)
        gateway.stop()
    }

    private func app(allowed: JSONValue) throws -> ConnectApp {
        let row: JSONValue = [
            "slug": "notion", "name": "Notion", "category": "Docs and files", "method": "mcp_oauth", "status": "connected",
            "allowed": allowed,
        ]
        let catalog = ConnectCatalog.make(catalog: [try row.decoded(as: PalCatalogEntry.self)], mcp: [])
        return try #require(catalog.apps.first)
    }

    @Test func aConnectedAppWithoutPermissionAsksToBeAllowedAndIsNotInUse() throws {
        let row = ConnectDesk.row(for: try app(allowed: false), context: ConnectDeskContext(botName: "Juno"))
        #expect(row.state == .notAllowed)
        #expect(row.state.actionTitle == "Allow")
        #expect(row.cardLine == "Connected, Juno doesn’t have permission yet")
        #expect(!row.isOnDesk)
        let busy = ConnectDesk.row(for: try app(allowed: false), context: ConnectDeskContext(botName: "Juno", busy: [row.id]))
        #expect(!busy.isOnDesk)
        #expect(ConnectDesk.row(for: try app(allowed: true), context: ConnectDeskContext(botName: "Juno")).state == .connected)
        #expect(ConnectDesk.row(for: try app(allowed: .null), context: ConnectDeskContext(botName: "Juno")).state == .connected)
    }

    @Test func theSavedCatalogKeepsThePermission() throws {
        let row: JSONValue = ["slug": "notion", "name": "Notion", "method": "mcp_oauth", "status": "connected", "allowed": false]
        let snapshot = ConnectCatalogSnapshot(connectors: [row], presets: nil, skills: nil, servers: nil)
        #expect(snapshot.connectors?.first?["allowed"] == false)
    }
}
