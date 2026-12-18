import Foundation
import PalProtocol

@testable import Pal
@testable import PalChat

extension HarnessScenarios {
    private struct ClarifyRig {
        var timeline = Timeline()
        private var seq = 0
        private(set) var stored: [TimelineEntryWire] = []
        private var rowID = 0

        init(epoch: String = "e1", prompts: [String] = []) throws {
            let cards: [JSONValue] = prompts.map { Self.card($0) }
            let object: JSONValue = ["session_id": "s1", "messages": [], "replay_epoch": .string(epoch), "last_sequence": 0, "prompts": .array(cards)]
            timeline.adoptLive(try JSONDecoder().decode(SessionSnapshot.self, from: JSONEncoder().encode(object)))
        }

        static func card(_ id: String) -> JSONValue {
            [
                "kind": "clarify", "prompt_id": .string("cq-\(id)"), "execution_generation": 2,
                "question": .string("Q \(id)?"), "choices": ["Yes", "No"],
            ]
        }

        mutating func send(_ type: String, _ payload: JSONValue) {
            seq += 1
            _ = timeline.apply(SessionEventFrame(event: SessionEvent(type: type, payload: payload), sessionID: "s1", seq: seq, replayEpoch: "e1"))
        }

        mutating func ask(_ id: String) { send("clarify.request", Self.card(id)) }

        mutating func store(_ role: TimelineEntryWire.Role, _ text: String, hidden: Bool = false) {
            rowID += 1
            stored.append(TimelineEntryWire(
                id: "e\(rowID)", role: role, text: text, timestamp: 1_000 + Double(rowID), displayKind: hidden ? "hidden" : nil, rowID: rowID
            ))
        }

        mutating func refresh() {
            timeline.mergeNewest(TimelinePageWire(entries: stored, older: nil, revision: "r\(stored.count)"))
        }

        mutating func postLive(_ text: String) {
            store(.user, "[Scheduled task ran]", hidden: true)
            store(.assistant, text)
            send("message.start", [:])
            send("message.complete", [
                "text": .string(text), "status": "complete", "outcome": "completed",
                "persisted_turn": ["row_ids": [.int(rowID)], "complete": false, "final_assistant_row_id": .int(rowID),
                                   "final_assistant_message_uid": .string("e\(rowID)"), "submission_id": .string("bot:\(rowID)")],
            ])
        }

        func snapshot(version: UInt64) -> TimelineSnapshot {
            TimelineSnapshot(
                version: version, sessionID: "s1", rows: timeline.rows(links: []), older: .start, isRunning: false,
                pendingPrompts: timeline.live.pendingPrompts, hasPendingConnection: false, lastError: nil,
                executionGeneration: timeline.live.executionGeneration, runningToolName: nil, streamingText: ""
            )
        }
    }

    private static func label(_ row: ChatRow) -> String {
        switch row.kind {
        case .user(let text, _): "user:\(text)"
        case .assistant(let parsed): "assistant:\(parsed.source)"
        case .clarify(let prompt): "card:\(prompt.question ?? "")"
        default: row.id
        }
    }

    static func queuedCardsOrder() throws -> HarnessResultLine {
        let live = try rebuildChatModel()
        var rig = try ClarifyRig()
        var version: UInt64 = 0
        func show() {
            version += 1
            live.apply(rig.snapshot(version: version))
        }
        rig.store(.user, "hello")
        rig.store(.assistant, "ok")
        rig.refresh()
        show()
        rig.postLive("Details A")
        show()
        rig.ask("A0")
        show()
        rig.refresh()
        show()
        rig.postLive("Details B")
        show()
        rig.ask("B0")
        rig.ask("B1")
        show()
        rig.refresh()
        show()
        rig.postLive("Details C")
        show()
        rig.ask("C0")
        show()
        rig.refresh()
        show()
        let liveOrder = live.rows.map(label)

        var reopened = try ClarifyRig(epoch: "e2", prompts: ["A0", "B0", "B1", "C0"])
        for entry in rig.stored { reopened.store(entry.role, entry.text, hidden: entry.displayKind != nil) }
        reopened.refresh()
        let fresh = try rebuildChatModel()
        fresh.apply(reopened.snapshot(version: 1))
        let reopenedOrder = fresh.rows.map(label)

        var failures: [String] = []
        if liveOrder != reopenedOrder {
            failures.append("live order \(liveOrder) differs from reopened order \(reopenedOrder)")
        }
        if liveOrder.isEmpty { failures.append("no rows were shown") }
        let result = HarnessResultLine(
            scenario: "S9.queuedCardsOrder", platform: HarnessHost.platform, run: HarnessOutput.runNumber, frames: 0,
            maxAbsAnchorDrift: 0, maxAbsTailGapAtRest: 0, maxTransientTailGap: 0, maxBlank: 0, pass: failures.isEmpty, failures: failures,
            notes: ["model-level: row order from the Timeline through ChatModel, live versus reopened; no window"]
        )
        HarnessOutput.report(result)
        return result
    }
}
