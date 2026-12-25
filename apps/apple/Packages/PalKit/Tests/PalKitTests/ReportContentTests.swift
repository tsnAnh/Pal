import Foundation
import PalBlackBox
import PalProtocol
import Testing

@testable import PalReport

struct ReportContentTests {
    @Test func withChatOffNoPlainTextAppearsInTheRequest() throws {
        let report = try ReportFixtures.make()
        let text = try ReportFixtures.json(report.params())
        #expect(!text.contains(ReportFixtures.token))
        #expect(!text.contains(ReportFixtures.chatLine))
        #expect(!text.contains("FAKE-CHAT-LINE-BETA"))
        #expect(report.params()["include_chat"] == .bool(false))
        #expect(report.params()["black_box"]?["chat"] == nil)
        #expect(report.chat == nil)
    }

    @Test func withChatOnThePlainTextIsOnlyInsideBlackBoxChat() throws {
        var draft = ReportDraft()
        draft.includeChat = true
        draft.chatScope = ReportFixtures.scope
        let report = try ReportFixtures.make(draft)
        let params = report.params()
        let chat = try #require(params["black_box"]?["chat"]?.stringValue)
        #expect(chat.contains(ReportFixtures.token))
        #expect(chat.contains(ReportFixtures.chatLine))
        #expect(chat.contains("FAKE-CHAT-LINE-BETA"))
        #expect(params["include_chat"] == .bool(true))
        var elsewhere = params.objectValue ?? [:]
        elsewhere["black_box"] = .object(["body": params["black_box"]?["body"] ?? .null])
        let rest = try ReportFixtures.json(.object(elsewhere))
        #expect(!rest.contains(ReportFixtures.token))
        #expect(!rest.contains(ReportFixtures.chatLine))
    }

    @Test func chatLinesCarryARelativeTimePrefixAndComeOldestFirst() throws {
        var draft = ReportDraft()
        draft.includeChat = true
        draft.chatScope = ReportFixtures.scope
        let chat = try #require(ReportFixtures.make(draft).chat)
        let lines = chat.split(separator: "\n").map(String.init)
        #expect(lines.count >= 3)
        #expect(lines.allSatisfy { $0.hasPrefix("-") || $0.hasPrefix("0") })
        let sendIndex = try #require(lines.firstIndex { $0.contains(ReportFixtures.token) })
        let replyIndex = try #require(lines.firstIndex { $0.contains("FAKE-CHAT-LINE-BETA") })
        #expect(sendIndex < replyIndex)
    }

    @Test func chatIsCappedAtTheServerLimitKeepingTheNewestWholeLines() throws {
        let run = BlackBoxScenario()
        let family = String(repeating: "\u{1F468}\u{200D}\u{1F469}\u{200D}\u{1F467}", count: 400)
        for index in 0..<90 {
            run.box.scoped(to: ReportFixtures.scope).row(.drawn, key: "row-\(index)", kind: .assistant, text: "N\(index)-\(family)-END")
            run.at(500)
        }
        var draft = ReportDraft()
        draft.includeChat = true
        draft.chatScope = ReportFixtures.scope
        let report = try ReportFixtures.make(draft, snapshot: run.box.snapshot())
        let chat = try #require(report.chat)
        #expect(chat.utf8.count <= ReportLimits.chatBytes)
        #expect(chat.contains("N89-"))
        #expect(!chat.contains("N0-"))
        let lines = chat.split(separator: "\n")
        #expect(lines.allSatisfy { $0.hasSuffix("-END") })
    }

    @Test func aBlackBoxOverOneMebibyteDropsTheOldestEntriesAndStaysValid() throws {
        let entries = (0..<30_000).map { BlackBoxEntry(t: $0, event: .server(name: "tool.start", key: "seq:\($0)", text: nil)) }
        let snapshot = BlackBoxSnapshot(
            platform: "macOS", capturedAt: Date(timeIntervalSince1970: 1_800_000_000), durationMs: 30_000,
            limits: .standard, stats: BlackBoxStats(), entries: entries
        )
        #expect(try snapshot.encoded().count > ReportLimits.blackBoxBytes)
        let report = try ReportFixtures.make(snapshot: snapshot)
        #expect(report.blackBoxBody.utf8.count <= ReportLimits.blackBoxBytes)
        let decoded = try BlackBoxSnapshot.decode(Data(report.blackBoxBody.utf8))
        #expect(decoded.entries.last?.t == 29_999)
        #expect((decoded.entries.first?.t ?? 0) > 0)
    }

    @Test func aScreenshotOverTheCapIsDroppedAndASmallOneIsSentAsBase64() throws {
        let png = Data([0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A]) + Data(repeating: 7, count: 64)
        let small = try ReportFixtures.make(screenshot: png)
        #expect(small.params()["screenshot"]?.stringValue == png.base64EncodedString())
        let huge = Data([0x89, 0x50, 0x4E, 0x47]) + Data(repeating: 7, count: ReportLimits.screenshotBytes)
        let dropped = try ReportFixtures.make(screenshot: huge)
        #expect(dropped.screenshot == nil)
        #expect(dropped.params()["screenshot"] == nil)
    }

    @Test func aDraftWithoutAScreenshotChoiceStillSendsNoneWhenNoneWasCaptured() throws {
        #expect(try ReportFixtures.make(screenshot: nil).params()["screenshot"] == nil)
    }

    @Test func theSentenceIsTrimmedAndCappedWithoutSplittingACharacter() {
        var draft = ReportDraft()
        draft.sentence = "  \n" + String(repeating: "e\u{301}", count: 1_500) + "  "
        let clean = draft.cleanSentence
        #expect(clean.unicodeScalars.count <= ReportLimits.sentenceScalars)
        #expect(clean.unicodeScalars.count == 2_000)
        #expect(clean.last == Character("e\u{301}"))
        draft.sentence = String(repeating: "a", count: 3_000)
        #expect(draft.cleanSentence.count == 2_000)
        draft.sentence = "   "
        #expect(draft.cleanSentence.isEmpty)
    }

    @Test func theProblemKeyAcceptsOnlyServerPatternParts() {
        #expect(ReportProblemKey(source: "chat.open", method: "session.resume", reason: "timeout", code: 4404) != nil)
        #expect(ReportProblemKey(source: "a/b:c-d_e.f", method: "x", reason: "y", code: nil) != nil)
        #expect(ReportProblemKey(source: "a,b", method: "x", reason: "y", code: nil) == nil)
        #expect(ReportProblemKey(source: "bad part", method: "x", reason: "y", code: nil) == nil)
        #expect(ReportProblemKey(source: "", method: "x", reason: "y", code: nil) == nil)
        #expect(ReportProblemKey(source: "caf\u{E9}", method: "x", reason: "y", code: nil) == nil)
        #expect(ReportProblemKey(source: String(repeating: "a", count: 129), method: "x", reason: "y", code: nil) == nil)
        #expect(ReportProblemKey(source: String(repeating: "a", count: 128), method: "x", reason: "y", code: nil) != nil)
    }

    @Test func theProblemRidesAlongOnlyWhenTheDraftHasOne() throws {
        #expect(try ReportFixtures.make().params()["problem"] == nil)
        var draft = ReportDraft()
        draft.problem = ReportProblemKey(source: "chat", method: "session.resume", reason: "timeout", code: 4404)
        let problem = try #require(ReportFixtures.make(draft).params()["problem"])
        #expect(problem == ["source": "chat", "method": "session.resume", "reason": "timeout", "code": 4_404])
    }

    @Test func theKeyIsRandomHexThatSatisfiesTheServerPattern() throws {
        let first = ReportBuilder.newKey()
        let second = ReportBuilder.newKey()
        #expect(first != second)
        #expect(first.count == 32)
        #expect(first.range(of: "^[A-Za-z0-9-]{16,64}$", options: .regularExpression) != nil)
        #expect(try ReportFixtures.make(key: first).params()["key"]?.stringValue == first)
    }

    @Test func deviceAndVersionAreCappedToTheServerLimits() throws {
        var context = ReportFixtures.context
        context.device = String(repeating: "d", count: 300)
        context.appVersion = String(repeating: "v", count: 300)
        let report = try ReportBuilder.make(draft: ReportDraft(), snapshot: ReportFixtures.chatSnapshot(), screenshot: nil, context: context, now: Date())
        #expect(report.params()["device"]?.stringValue?.count == 128)
        #expect((report.params()["app_version"]?.stringValue?.count ?? 999) <= 64)
    }

    @Test func theRequestHasExactlyTheServerFields() throws {
        var draft = ReportDraft()
        draft.sentence = "the list went blank"
        let params = try ReportFixtures.make(draft, screenshot: Data([0xFF, 0xD8, 0xFF, 0x00])).params()
        let keys = Set(params.objectValue?.keys.map { $0 } ?? [])
        #expect(keys == ["key", "sentence", "device", "app_version", "black_box", "include_chat", "screenshot"])
        #expect(params["black_box"]?["version"] == 1)
        #expect(params["sentence"] == "the list went blank")
    }

    @Test func anOutgoingReportSurvivesACodableRoundTrip() throws {
        var draft = ReportDraft()
        draft.includeChat = true
        draft.chatScope = ReportFixtures.scope
        let report = try ReportFixtures.make(draft, screenshot: Data([0xFF, 0xD8, 0xFF, 0x00]))
        let again = try JSONDecoder().decode(OutgoingReport.self, from: JSONEncoder().encode(report))
        #expect(again == report)
    }
}
