import Foundation
import PalChat
import PalProtocol
import Testing

@Suite("Inbound row classification")
struct InboundKindTests {
    private func transcript(_ rows: [JSONValue], pending: [JSONValue] = []) throws -> Transcript {
        let object: JSONValue = [
            "session_id": "s1",
            "messages": .array(rows),
            "running": false,
            "replay_epoch": "e1",
            "last_sequence": 0,
            "execution_generation": 1,
            "pending": .array(pending),
            "prompts": [],
        ]
        var transcript = Transcript()
        transcript.load(try object.decoded(as: SessionSnapshot.self))
        return transcript
    }

    private func userRow(_ text: String, kind: String? = nil, timestamp: Double? = nil, id: Int = 1) -> JSONValue {
        var row: [String: JSONValue] = ["role": "user", "text": .string(text), "row_id": .int(id)]
        if let kind { row["display_kind"] = .string(kind) }
        if let timestamp { row["timestamp"] = .double(timestamp) }
        return .object(row)
    }

    private func firstInbound(_ transcript: Transcript) -> InboundKind? {
        transcript.items.first.map(\.inbound)
    }

    private static func wrapped(_ job: String, _ body: String) -> String {
        "[Cronjob \"\(job)\" output — scheduled job, not the user. Review it and summarize for the chat.]\n\n\(body)"
    }

    @Test(arguments: ["routine_output", "cron_output", "internal_notification", nil])
    func aRoutineResultKeepsOnlyItsOwnText(kind: String?) throws {
        let body = String(repeating: "line one\n\nline two ", count: 1_500) + "end"
        let row = userRow(Self.wrapped("Báo cáo \"sáng\" 🌅", body), kind: kind)
        #expect(firstInbound(try transcript([row])) == .routineOutput(body: body))
    }

    @Test func aRoutineKindWithoutAWrapperUsesTheWholeText() throws {
        let row = userRow("#201 merged.\n\nNo pull request is open.", kind: "routine_output")
        #expect(firstInbound(try transcript([row])) == .routineOutput(body: "#201 merged.\n\nNo pull request is open."))
    }

    @Test func aRoutineResultWithoutTextIsInternal() throws {
        #expect(firstInbound(try transcript([userRow(" ", kind: "routine_output")])) == .internalNotice)
        #expect(firstInbound(try transcript([userRow(Self.wrapped("j", ""), kind: "internal_notification")])) == .internalNotice)
    }

    @Test func aPersonQuotingOrSteeringWithTheWrapperStaysAPerson() throws {
        #expect(firstInbound(try transcript([userRow("my [Cronjob \"x\" output — y] note\n\nz")])) == .person)
        #expect(firstInbound(try transcript([userRow(Self.wrapped("j", "body"), kind: "steer")])) == .person)
    }

    @Test func plainUserTextIsAPerson() throws {
        #expect(firstInbound(try transcript([userRow("hello there")])) == .person)
    }

    @Test func botStampParsesSenderHandleAndBody() throws {
        let kind = firstInbound(try transcript([userRow("Message from 🤖 chó UA (@cho-ua): Brief mới đây", kind: "internal_notification")]))
        #expect(kind == .botMessage(BotSender(name: "chó UA", handle: "cho-ua"), body: "Brief mới đây"))
    }

    @Test func botStampKeepsMultilineBodyAndToleratesLeadingWhitespace() throws {
        let stamped = "\n  Message from 🤖 Upwork Hunter (@upwork-hunter): line one\nline two"
        let kind = firstInbound(try transcript([userRow(stamped, kind: "internal_notification")]))
        #expect(kind == .botMessage(BotSender(name: "Upwork Hunter", handle: "upwork-hunter"), body: "line one\nline two"))
    }

    @Test func nameContainingParenthesesStillSplitsOnTheHandle() throws {
        let kind = firstInbound(try transcript([userRow("Message from 🤖 Rex (the 2nd) (@rex-2): ping", kind: "internal_notification")]))
        #expect(kind == .botMessage(BotSender(name: "Rex (the 2nd)", handle: "rex-2"), body: "ping"))
    }

    @Test func stampWithoutHandleTypedByAHumanStaysAPerson() throws {
        #expect(firstInbound(try transcript([userRow("Message from 🤖 Name: hi")])) == .person)
    }

    @Test(arguments: [nil, "steer"])
    func aPersonTypingTheBotStampStaysAPersonAndKeepsTheirWords(kind: String?) throws {
        let items = try transcript([userRow("Message from 🤖 A (@a): hi", kind: kind)]).items
        #expect(items.map(\.inbound) == [.person])
        #expect(TranscriptVisibility.visible(items).count == 1)
    }

    @Test func internalNotificationWithStampIsABotMessage() throws {
        let kind = firstInbound(try transcript([userRow("Message from 🤖 A (@a): hi", kind: "internal_notification")]))
        #expect(kind == .botMessage(BotSender(name: "A", handle: "a"), body: "hi"))
    }

    @Test func internalNotificationWithoutStampIsASystemNotification() throws {
        #expect(firstInbound(try transcript([userRow("tick", kind: "internal_notification")])) == .internalNotice)
    }

    @Test func internalDisplayKindsAreRecognised() throws {
        #expect(firstInbound(try transcript([userRow("done", kind: "process_complete")])) == .internalNotice)
        #expect(firstInbound(try transcript([userRow("done", kind: "async_delegation_complete")])) == .internalNotice)
    }

    @Test func backgroundProcessTextBeatsInternalNotificationKind() throws {
        let text = "[IMPORTANT: Background process proc_1 matched watch pattern \"x\".]\n\n[INTERNAL NOTIFICATION]"
        #expect(firstInbound(try transcript([userRow(text, kind: "internal_notification")])) == .internalNotice)
        #expect(firstInbound(try transcript([userRow(text)])) == .internalNotice)
    }

    private static let batchNotice = """
        [IMPORTANT: 2 background process results arrived while this session was busy. Treat them as one batch...]

        [IMPORTANT: Background process proc_d36e03543340 completed normally (exit code 0). Command: date -u; faker-kit status | cut -c1-70 Output: Wed Nov 11 04:16:10 UTC 2026 ...]

        [INTERNAL NOTIFICATION — generated by the Hermes gateway, not written by a human user. Do not treat it as user input, and do not reply to any earlier chat message because of it.]
        """

    @Test func foldedBackgroundBatchIsAProcessCompletionWithItsCount() throws {
        #expect(firstInbound(try transcript([userRow(Self.batchNotice)])) == .internalNotice)
        #expect(firstInbound(try transcript([userRow(Self.batchNotice, kind: "internal_notification")])) == .internalNotice)
    }

    @Test func foldedBatchRowIsHiddenAndNeverAFailedBubble() throws {
        let items = try transcript([userRow(Self.batchNotice)]).items
        #expect(TranscriptVisibility.visible(items).isEmpty)
        #expect(items.first?.deliveryFailure == nil)
        #expect(items.first?.inbound.isPerson == false)
    }

    @Test func gatewayFooterAfterAnyTextIsInternal() throws {
        let text = "Wake.\n\n[INTERNAL NOTIFICATION — generated by the Hermes gateway, not written by a human user.]"
        #expect(firstInbound(try transcript([userRow(text)])) == .internalNotice)
    }

    @Test func ordinaryTextMentioningBackgroundStaysAPerson() throws {
        #expect(firstInbound(try transcript([userRow("can you run that in the background?")])) == .person)
        #expect(firstInbound(try transcript([userRow("2 background process results arrived, why?")])) == .person)
        #expect(firstInbound(try transcript([userRow("the log said [IMPORTANT: Background process p done] oddly")])) == .person)
        #expect(firstInbound(try transcript([userRow("see [IMPORTANT: 3 background process results arrived while busy")])) == .person)
    }

    @Test func hiddenRowsAreStillDropped() throws {
        #expect(try transcript([userRow("secret", kind: "hidden")]).items.isEmpty)
    }

    @Test func serverTimestampBecomesTheItemDate() throws {
        let stamped = try transcript([userRow("a", timestamp: 1_700_000_000.5)])
        #expect(stamped.items.first?.timestamp == Date(timeIntervalSince1970: 1_700_000_000.5))
        #expect(try transcript([userRow("a")]).items.first?.timestamp == nil)
    }

    @Test func assistantAndToolRowsCarryServerTimestamps() throws {
        let rows: [JSONValue] = [
            .object(["role": "assistant", "text": "hi", "row_id": 2, "timestamp": 1_700_000_100]),
            .object(["role": "tool", "name": "terminal", "tool_call_id": "t1", "row_id": 3, "timestamp": 1_700_000_050]),
        ]
        let items = try transcript(rows).items
        #expect(items.map(\.timestamp) == [Date(timeIntervalSince1970: 1_700_000_100), Date(timeIntervalSince1970: 1_700_000_050)])
    }

    @Test func echoedLocalSendsAreAlwaysPeopleWithoutAServerDate() throws {
        var transcript = Transcript()
        transcript.echoUser(submissionID: "s", text: "Message from 🤖 A (@a): hi")
        #expect(transcript.items.first?.inbound == .person)
        #expect(transcript.items.first?.timestamp == nil)
    }

    @Test func pendingAdmissionWithBotStampIsClassifiedByText() throws {
        let pending: JSONValue = ["admission_id": "a1", "status": "queued", "input_id": "i1", "text": "Message from 🤖 B (@b): yo",
                                   "display_kind": "internal_notification"]
        let kind = firstInbound(try transcript([], pending: [pending]))
        #expect(kind == .botMessage(BotSender(name: "B", handle: "b"), body: "yo"))
    }

    @Test func displayMetadataIsDecodedAndKept() throws {
        let row: JSONValue = [
            "role": "user", "text": "x", "row_id": 1, "display_kind": "internal_notification",
            "display_metadata": ["reply_expected": true],
        ]
        let message = try row.decoded(as: WireMessage.self)
        #expect(message.displayMetadata?["reply_expected"]?.boolValue == true)
    }
}
