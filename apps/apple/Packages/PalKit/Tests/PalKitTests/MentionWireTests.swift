import Foundation
@testable import PalChat
import PalProtocol
import PalTransport
import Testing

@Suite("Mention wire")
struct MentionWireTests {
    @Test("an outbox entry persisted before mentions existed still decodes")
    func oldEntryDecodes() throws {
        let json = """
        {"submissionID":"s","botID":"b","text":"hi","attachments":[],"createdAt":1,"state":{"pending":{}},"attempts":0}
        """
        let entry = try JSONDecoder().decode(OutboxEntry.self, from: Data(json.utf8))
        #expect(entry.mentions.isEmpty)
        let roundTrip = try JSONDecoder().decode(OutboxEntry.self, from: JSONEncoder().encode(
            OutboxEntry(submissionID: "s", botID: "b", text: "hi", attachments: [], mentions: ["ana"], createdAt: Date(), state: .pending, attempts: 0)
        ))
        #expect(roundTrip.mentions == ["ana"])
    }

    @Test("enqueue keeps mentions and its old call shape still works")
    func enqueue() async throws {
        let directory = FileManager.default.temporaryDirectory.appendingPathComponent("mention-\(UUID().uuidString)")
        let outbox = try Outbox(directory: directory, submitter: NoopSubmitter())
        let plain = try await outbox.enqueue(botID: "b", text: "hi")
        let tagged = try await outbox.enqueue(botID: "b", text: "hi", mentions: ["ana", "bob"])
        #expect(plain.mentions.isEmpty)
        #expect(tagged.mentions == ["ana", "bob"])
        #expect(await outbox.snapshot().last?.mentions == ["ana", "bob"])
    }

    @Test("submit sends mentions as ids only when there are some, and decodes outcomes")
    func submitParams() async throws {
        let script = TimelineScript(entries: [])
        script.override("prompt.submit") { _ in
            .result([
                "admission_id": "a", "status": "queued",
                "mentions": [["bot": "ana", "status": "delivered"], ["bot": "bob", "status": "offline"], ["bot": "cat", "status": "weird"]],
            ])
        }
        let gateway = try await FakeGateway.start(script.handle)
        let session = ChatSession(profile: "bot", connector: script.connector(gateway.url))
        try await session.start()
        let tagged = OutboxEntry(
            submissionID: "s1", botID: "bot", text: "@Ana hi", attachments: [], mentions: ["ana", "bob"],
            createdAt: Date(), state: .pending, attempts: 0
        )
        let plain = OutboxEntry(submissionID: "s2", botID: "bot", text: "hi", attachments: [], createdAt: Date(), state: .pending, attempts: 0)
        let status = try await session.submit(tagged, files: [])
        _ = try await session.submit(plain, files: [])
        let params = script.calls("prompt.submit")
        #expect(params[0]["mentions"] == .array([.string("ana"), .string("bob")]))
        #expect(params[1]["mentions"] == nil)
        #expect(status.mentionOutcomes == [
            MentionOutcome(botID: "ana", status: .delivered),
            MentionOutcome(botID: "bob", status: .offline),
            MentionOutcome(botID: "cat", status: .failed),
        ])
        await session.close()
        gateway.stop()
    }

    @Test("a result without mentions decodes to no outcomes")
    func absent() throws {
        let status = try JSONValue.object(["admission_id": "a", "status": "queued"]).decoded(as: AdmissionStatus.self)
        #expect(status.mentionOutcomes.isEmpty)
    }
}

private struct NoopSubmitter: OutboxSubmitter {
    func submit(_ entry: OutboxEntry, files: [OutgoingFile]) async throws -> AdmissionStatus {
        throw GatewayTransportError.timedOut
    }
}
