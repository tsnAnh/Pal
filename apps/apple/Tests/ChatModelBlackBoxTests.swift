import Foundation
import PalBlackBox
import PalProtocol
import Testing

@testable import Pal
@testable import PalChat

@MainActor
@Suite("The chat list is recorded for the black box")
struct ChatModelBlackBoxTests {
    private let prompt = PendingPrompt(
        kind: .clarify, promptID: "srq-1", executionGeneration: 1, question: "Mac or iPhone?", multiSelect: false,
        questions: [ClarifyQuestion(qid: "q0", question: "Mac or iPhone?", choices: ["Mac", "iPhone"])]
    )

    private func recordedModel() throws -> (ChatModel, BlackBox) {
        let model = try rebuildChatModel()
        let box = BlackBox()
        model.blackBox = box
        return (model, box)
    }

    private func rowEvents(_ box: BlackBox) -> [BlackBoxEvent] {
        box.snapshot().entries.map(\.event).filter { if case .row = $0 { true } else { false } }
    }

    @Test("a card that settles into its answer in the same row is a change, never a removal")
    func settledCardChangesInPlace() throws {
        let (model, box) = try recordedModel()
        var world = RebuildWorld()
        world.append(rebuildUser("u1", "ask me", at: rebuildAt(0)))
        world.append(TranscriptItem(id: "prompt:srq-1", content: .clarify(PromptCard(prompt: prompt)), timestamp: rebuildAt(5)))
        model.apply(world.snapshot(version: 1))
        model.markSettled(prompt, ClarifySettled(question: "Mac or iPhone?", answer: "Mac"), since: .now)
        let cards = rowEvents(box).compactMap { event -> BlackBoxRowChange? in
            if case .row(let change, _, .clarify, _, _) = event { change } else { nil }
        }
        #expect(cards == [.drawn])
        let answered = rowEvents(box).compactMap { event -> BlackBoxRowChange? in
            if case .row(let change, _, .clarifyAnswered, _, _) = event { change } else { nil }
        }
        #expect(answered == [.changed])
        #expect(!rowEvents(box).contains { if case .row(.removed, _, _, _, _) = $0 { true } else { false } })
    }

    @Test("a streaming reply is recorded without text until it finishes")
    func streamingReplyHasNoText() throws {
        let (model, box) = try recordedModel()
        var world = RebuildWorld()
        world.append(rebuildUser("u1", "hello", at: rebuildAt(0)))
        world.append(rebuildAssistant("a1", "partial words", streaming: true, at: rebuildAt(1)))
        model.apply(world.snapshot(version: 1))
        world.editLast { $0 = rebuildAssistant("a1", "partial words and the rest", at: rebuildAt(1)) }
        model.apply(world.snapshot(version: 2))
        let assistant = rowEvents(box).compactMap { event -> (BlackBoxRowChange, Int?)? in
            if case .row(let change, _, .assistant, _, let text) = event { (change, text?.length) } else { nil }
        }
        #expect(assistant.count == 2)
        #expect(assistant.first?.1 == nil)
        #expect(assistant.last?.1 == "partial words and the rest".count)
    }

    @Test("rows of other bots, forms, connections and notices are never recorded")
    func unrecordedKinds() {
        let sender = BotSender(name: "Other", handle: "other")
        let rows: [ChatRow] = [
            ChatRow(id: "n1", kind: .notice(.botMessage(sender, body: "made-up line from another bot"))),
            ChatRow(id: "n2", kind: .noProvider),
            ChatRow(id: "u1", kind: .user(text: "made-up", delivery: .sent)),
        ]
        let changes = ChatRowRecording.changes(from: [], to: rows)
        #expect(changes.map(\.row.id) == ["u1"])
    }

    @Test("a sent row carries its submission id and nothing else is guessed")
    func submissionFromRowID() {
        let sent = ChatRow(id: "submission:abc", kind: .user(text: "made-up", delivery: .sending))
        let stored = ChatRow(id: "row:12", kind: .user(text: "made-up", delivery: .sent))
        #expect(ChatRowRecording.submission(of: sent) == "abc")
        #expect(ChatRowRecording.submission(of: stored) == nil)
    }

    @Test("a streamed reply that finishes through the streaming patch is recorded with its text")
    func streamingPatchCommitIsRecorded() throws {
        let (model, box) = try recordedModel()
        var world = RebuildWorld()
        world.append(rebuildUser("u1", "hello", at: rebuildAt(0)))
        world.append(rebuildAssistant("a1", "partial words", streaming: true, at: rebuildAt(1)))
        model.apply(world.snapshot(version: 1))
        world.editLast { $0 = rebuildAssistant("a1", "partial words and the rest", at: rebuildAt(1)) }
        let finished = try rebuildChatModel()
        finished.apply(world.snapshot(version: 2))
        let row = try #require(finished.rows.last)
        let made = try #require(finished.built[row.id])
        model.showRecording(StreamingRowPatch(sourceID: row.id, row: row, built: made))
        let texts = rowEvents(box).compactMap { event -> Int? in
            if case .row(.changed, _, .assistant, _, let text?) = event { text.length } else { nil }
        }
        #expect(texts == ["partial words and the rest".count])
    }

    @Test("a bot-to-bot message in the chat is never recorded, not even a row, and its text is on no disk")
    func botMessageRowLeavesNoTrace() async throws {
        let (model, _) = try recordedModel()
        let url = FileManager.default.temporaryDirectory.appendingPathComponent("blackbox-\(UUID().uuidString).json")
        defer { try? FileManager.default.removeItem(at: url) }
        let stored = BlackBox(store: BlackBoxStore(fileURL: url))
        model.blackBox = stored
        let line = "made-up private line 9917"
        var world = RebuildWorld()
        world.append(rebuildUser("u1", "owner says hello", at: rebuildAt(0)))
        var botItem = rebuildUser("u2", "Message from \u{1F916} Other Bot (@other-bot): \(line)", at: rebuildAt(1))
        botItem.inbound = .botMessage(BotSender(name: "Other Bot", handle: "other-bot"), body: line)
        world.append(botItem)
        model.apply(world.snapshot(version: 1))
        let keys = stored.snapshot().entries.compactMap { entry -> String? in
            if case .row(_, let key, _, _, _) = entry.event { key } else { nil }
        }
        #expect(keys.count == 1)
        #expect(!model.rows.isEmpty)
        await stored.flush()
        let onDisk = try String(contentsOf: url, encoding: .utf8)
        for secret in ["9917", "Other Bot", "other-bot", line] { #expect(!onDisk.contains(secret)) }
    }

    @Test("a user row that carries an attachment is recorded without text")
    func attachmentRowCarriesNoText() {
        var row = ChatRow(id: "submission:a1", kind: .user(text: "FAKE-statement-3310.pdf", delivery: .sent))
        row.files = [FileReference(path: "/made-up/FAKE-statement-3310.pdf", directive: "FILE")]
        #expect(ChatRowRecording.text(of: row) == nil)
        let typed = ChatRow(id: "submission:a2", kind: .user(text: "made-up note", delivery: .sent))
        #expect(ChatRowRecording.text(of: typed) == "made-up note")
    }
}
