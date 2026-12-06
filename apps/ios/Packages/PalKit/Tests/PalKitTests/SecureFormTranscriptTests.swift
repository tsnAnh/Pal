import Foundation
@testable import PalChat
import PalProtocol
import Testing

@Suite("Secure form in the transcript")
struct SecureFormTranscriptTests {
    private let canary = "CANARY-key-5d1e"

    private func frame(_ type: String, _ payload: JSONValue, seq: Int) -> SessionEventFrame {
        SessionEventFrame(event: SessionEvent(type: type, payload: payload), sessionID: "s1", seq: seq, replayEpoch: "e1")
    }

    private func liveTranscript() throws -> Transcript {
        var transcript = Transcript()
        let snapshot: JSONValue = ["session_id": "s1", "messages": [], "replay_epoch": "e1", "last_sequence": 0]
        _ = transcript.reconcile(with: try snapshot.decoded(as: SessionSnapshot.self))
        return transcript
    }

    private func cards(_ transcript: Transcript) -> [SecureFormCard] {
        transcript.items.compactMap(\.secureFormCard)
    }

    private func settled(_ status: String, seq: Int) -> SessionEventFrame {
        frame("form.settled", ["prompt_id": "f1", "execution_generation": 1, "status": .string(status)], seq: seq)
    }

    @Test func aFormRequestBecomesOnePendingCard() throws {
        var transcript = try liveTranscript()
        _ = transcript.apply(frame("form.request", SecureFormFixture.requestPayload(), seq: 1))
        _ = transcript.apply(frame("form.request", SecureFormFixture.requestPayload(), seq: 2))
        let card = try #require(cards(transcript).first)
        #expect(cards(transcript).count == 1)
        #expect(card.promptID == "f1" && card.executionGeneration == 1 && card.isPending)
        #expect(card.record == nil)
        #expect(transcript.items.map(\.id) == ["prompt:f1"])
        #expect(transcript.pendingPrompts.isEmpty)
    }

    @Test func aSubmittedFormStaysAsARedactedRecord() throws {
        var transcript = try liveTranscript()
        _ = transcript.apply(frame("form.request", SecureFormFixture.requestPayload(
            kind: "credential",
            fields: [SecureFormFixture.emailField, SecureFormFixture.passwordField, SecureFormFixture.recoveryField],
            extra: ["site": "billing.example.com"]
        ), seq: 1))
        transcript.noteFormProvided(promptID: "f1", fieldIDs: ["email", "pw"])
        _ = transcript.apply(settled("submitted", seq: 2))
        let card = try #require(cards(transcript).first)
        let record = try #require(card.record)
        #expect(record.outcome == .submitted && record.kind == .credential && record.site == "billing.example.com")
        #expect(record.entries.map(\.label) == ["Email or username", "Password", "Recovery code"])
        #expect(record.entries.map(\.provided) == [true, true, false])
        #expect(record.time != nil)
        #expect(!card.isPending)
    }

    @Test func withoutALocalNoteEveryRequiredFieldCountsAsProvided() throws {
        var transcript = try liveTranscript()
        _ = transcript.apply(frame("form.request", SecureFormFixture.requestPayload(
            kind: "credential", fields: [SecureFormFixture.emailField, SecureFormFixture.recoveryField]
        ), seq: 1))
        _ = transcript.apply(settled("submitted", seq: 2))
        #expect(try #require(cards(transcript).first?.record).entries.map(\.provided) == [true, false])
    }

    @Test func cancelledAndExpiredRecordsSendNothing() throws {
        for (status, outcome) in [("cancelled", SecureFormCard.Outcome.cancelled), ("expired", .expired)] {
            var transcript = try liveTranscript()
            _ = transcript.apply(frame("form.request", SecureFormFixture.requestPayload(), seq: 1))
            transcript.noteFormProvided(promptID: "f1", fieldIDs: ["key"])
            _ = transcript.apply(settled(status, seq: 2))
            let record = try #require(cards(transcript).first?.record)
            #expect(record.outcome == outcome)
            #expect(record.entries.map(\.provided) == [false])
        }
    }

    @Test func anExpiredRecordShowsTheRequestExpiryTime() throws {
        var transcript = try liveTranscript()
        _ = transcript.apply(frame("form.request", SecureFormFixture.requestPayload(), seq: 1))
        _ = transcript.apply(settled("expired", seq: 2))
        #expect(try #require(cards(transcript).first?.record).time == Date(timeIntervalSince1970: SecureFormFixture.expiry))
    }

    @Test func aSecondSettledEventDoesNotChangeTheRecord() throws {
        var transcript = try liveTranscript()
        _ = transcript.apply(frame("form.request", SecureFormFixture.requestPayload(), seq: 1))
        _ = transcript.apply(settled("submitted", seq: 2))
        _ = transcript.apply(settled("cancelled", seq: 3))
        #expect(cards(transcript).first?.outcome == .submitted)
    }

    @Test func theRecordCarriesNoValueEvenWhenTheBotEchoesNothing() throws {
        var transcript = try liveTranscript()
        _ = transcript.apply(frame("form.request", SecureFormFixture.requestPayload(), seq: 1))
        transcript.noteFormProvided(promptID: "f1", fieldIDs: ["key"])
        _ = transcript.apply(settled("submitted", seq: 2))
        let rendered = "\(transcript.items)" + "\(transcript.summary())"
        #expect(!rendered.contains(canary))
        #expect(transcript.summary().conversation.isEmpty)
    }

    @Test func aReplayedFormPromptComesBackAsAPendingCard() throws {
        var transcript = Transcript()
        let snapshot: JSONValue = [
            "session_id": "s1", "messages": [], "replay_epoch": "e1", "last_sequence": 4,
            "prompts": [SecureFormFixture.requestPayload()],
        ]
        transcript.load(try snapshot.decoded(as: SessionSnapshot.self))
        #expect(cards(transcript).map(\.promptID) == ["f1"])
        #expect(cards(transcript).first?.isPending == true)
    }

    @Test func aSettledRecordSurvivesAReload() throws {
        var transcript = try liveTranscript()
        _ = transcript.apply(frame("form.request", SecureFormFixture.requestPayload(), seq: 1))
        _ = transcript.apply(settled("submitted", seq: 2))
        let snapshot: JSONValue = ["session_id": "s1", "messages": [], "replay_epoch": "e2", "last_sequence": 9]
        transcript.load(try snapshot.decoded(as: SessionSnapshot.self))
        #expect(cards(transcript).first?.outcome == .submitted)
    }

    @Test func aFormWithAnUnknownKindIsIgnored() throws {
        var transcript = try liveTranscript()
        _ = transcript.apply(frame("form.request", SecureFormFixture.requestPayload(kind: "teleport"), seq: 1))
        #expect(cards(transcript).isEmpty)
    }
}
