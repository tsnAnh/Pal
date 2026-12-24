import Foundation
import PalBlackBox
import Testing

@testable import PalReport

struct ReportChatScopeTests {
    private let alpha = "FAKE-CHAT-LINE-ALPHA"
    private let beta = "FAKE-CHAT-LINE-BETA"

    private func twoChats() -> BlackBoxSnapshot {
        let run = BlackBoxScenario()
        let first = run.box.scoped(to: "bot-a")
        let second = run.box.scoped(to: "bot-b")
        first.send(key: "submit-a", text: "ask \(alpha)")
        first.row(.drawn, key: "row-a", kind: .assistant, text: "answer \(alpha)")
        run.at(500)
        second.send(key: "submit-b", text: "ask \(beta)")
        second.row(.drawn, key: "row-b", kind: .assistant, text: "answer \(beta)")
        run.at(500)
        return run.box.snapshot()
    }

    private func chat(scope: String?, includeChat: Bool = true) throws -> String? {
        let draft = ReportDraft(includeChat: includeChat, chatScope: scope)
        return try ReportFixtures.make(draft, snapshot: twoChats()).chat
    }

    @Test func aReportFromOneChatCarriesOnlyThatChatsText() throws {
        let text = try #require(try chat(scope: "bot-b"))
        #expect(text.contains(beta))
        #expect(!text.contains(alpha))
        let other = try #require(try chat(scope: "bot-a"))
        #expect(other.contains(alpha))
        #expect(!other.contains(beta))
    }

    @Test func aReportMadeOutsideAnyChatSendsAnEmptyChatEvenWithChatOn() throws {
        #expect(try chat(scope: nil) == "")
        let report = try ReportFixtures.make(ReportDraft(includeChat: true), snapshot: twoChats())
        let params = try ReportFixtures.json(report.params())
        #expect(!params.contains(alpha))
        #expect(!params.contains(beta))
        #expect(report.params()["include_chat"] == .bool(true))
    }

    @Test func withChatOffNoChatIsSentWhateverTheScope() throws {
        #expect(try chat(scope: "bot-b", includeChat: false) == nil)
    }

    @Test func theChatScopeNeverReachesTheReportBody() throws {
        let report = try ReportFixtures.make(ReportDraft(includeChat: true, chatScope: "bot-b"), snapshot: twoChats())
        #expect(!report.blackBoxBody.contains("bot-a"))
        #expect(!report.blackBoxBody.contains("bot-b"))
    }

    @Test func theEncodedBlackBoxIsByteIdenticalWithAndWithoutScopes() throws {
        func recorded(scoped: Bool) throws -> Data {
            let run = BlackBoxScenario()
            let recorder: any BlackBoxRecording = scoped ? run.box.scoped(to: "bot-a") : run.box
            recorder.connection(.live)
            run.at(300)
            recorder.send(key: "submit-1", text: "ask \(alpha)")
            recorder.row(.drawn, key: "row-1", kind: .assistant, text: "answer \(alpha)")
            recorder.server(name: "message.complete", key: "seq:1", text: "answer \(alpha)")
            run.at(300)
            return try run.box.snapshot(now: Date(timeIntervalSince1970: 1_800_000_000)).encoded()
        }
        #expect(try recorded(scoped: true) == recorded(scoped: false))
        let json = String(bytes: try recorded(scoped: true), encoding: .utf8) ?? ""
        #expect(!json.contains("scope"))
        #expect(!json.contains("bot-a"))
    }

    @Test func aScopeIsInvisibleToEntryEquality() {
        let event = BlackBoxEvent.connection(state: .live)
        #expect(BlackBoxEntry(t: 1, event: event, scope: "bot-a") == BlackBoxEntry(t: 1, event: event))
    }
}
