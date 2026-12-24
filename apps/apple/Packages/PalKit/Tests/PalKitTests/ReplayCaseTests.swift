import Foundation
@testable import PalChat
import PalProtocol
import Testing

struct ReplayCase: Decodable, Sendable, CustomTestStringConvertible {
    struct Echo: Decodable, Sendable {
        let text: String
        let submission: String
    }

    struct Event: Decodable, Sendable {
        let type: String
        let payload: JSONValue?
    }

    struct Entries: Decodable, Sendable {
        let entries: [JSONValue]
    }

    struct Step: Decodable, Sendable {
        let echo: Echo?
        let event: Event?
        let page: Entries?
        let resync: Entries?
    }

    struct Expect: Decodable, Sendable {
        let cardStays: Bool?
        let finalContains: [String]?
    }

    let replay: Int
    let id: String
    let layer: String
    let title: String?
    let steps: [Step]
    let expect: Expect

    var testDescription: String { id }
}

private enum ReplayCases {
    static let variable = "PAL_REPLAY_CASES"

    static var root: URL {
        if let path = ProcessInfo.processInfo.environment[variable], !path.isEmpty {
            return URL(fileURLWithPath: path)
        }
        var url = URL(fileURLWithPath: #filePath)
        for _ in 0..<7 { url.deleteLastPathComponent() }
        return url.appendingPathComponent("tests/replay/cases", isDirectory: true)
    }

    static let loaded: (cases: [ReplayCase], problems: [String]) = {
        let fileManager = FileManager.default
        var isDirectory: ObjCBool = false
        guard fileManager.fileExists(atPath: root.path, isDirectory: &isDirectory) else {
            return ([], ["replay cases path does not exist: \(root.path)"])
        }
        let files = isDirectory.boolValue
            ? ((try? fileManager.contentsOfDirectory(at: root, includingPropertiesForKeys: nil)) ?? [])
                .filter { $0.pathExtension == "json" }.sorted { $0.lastPathComponent < $1.lastPathComponent }
            : [root]
        var cases: [ReplayCase] = []
        var problems: [String] = []
        for file in files {
            struct Layer: Decodable { let layer: String? }
            do {
                let data = try Data(contentsOf: file)
                guard try JSONDecoder().decode(Layer.self, from: data).layer == "timeline" else { continue }
                cases.append(try JSONDecoder().decode(ReplayCase.self, from: data))
            } catch {
                problems.append("\(file.lastPathComponent) does not decode: \(error)")
            }
        }
        return (cases, problems)
    }()
}

private struct Replay {
    var timeline = Timeline()
    var sequence = 0
    var frames: [[String]] = []
    var failures: [String] = []

    mutating func run(_ step: ReplayCase.Step) throws {
        if let echo = step.echo {
            timeline.echoUser(submissionID: echo.submission, text: echo.text)
        } else if let event = step.event {
            sequence += 1
            _ = timeline.apply(SessionEventFrame(
                event: SessionEvent(type: event.type, payload: event.payload),
                sessionID: "s1", seq: sequence, replayEpoch: "e1", executionGeneration: 1
            ))
        } else if let page = step.page {
            _ = timeline.mergeNewest(try wirePage(page))
        } else if let resync = step.resync {
            sequence += 100
            let snapshot: JSONValue = [
                "session_id": "s1", "replay_epoch": "e1", "last_sequence": .int(sequence), "execution_generation": 1, "running": true,
            ]
            timeline.forceLive(try snapshot.decoded(as: SessionSnapshot.self))
            _ = timeline.mergeNewest(try wirePage(resync))
        } else {
            failures.append("step \(frames.count) has no known action")
        }
        frames.append(timeline.rows(links: []).map { Self.label($0.item) })
    }

    private func wirePage(_ page: ReplayCase.Entries) throws -> TimelinePageWire {
        TimelinePageWire(entries: try page.entries.map { try $0.decoded(as: TimelineEntryWire.self) }, older: nil, revision: "r\(sequence)")
    }

    private static func label(_ item: TranscriptItem) -> String {
        switch item.content {
        case .user(let text, _): "U:" + text
        case .assistant(let text, _, _): "A:" + text.trimmingCharacters(in: .whitespacesAndNewlines)
        case .clarify, .clarifyAnswered: "card"
        case .tool(let call): "tool:" + call.toolID
        default: "other"
        }
    }
}

private func isSubsequence(_ wanted: [String], of labels: [String]) -> Bool {
    var remaining = wanted[...]
    for label in labels where label == remaining.first { remaining = remaining.dropFirst() }
    return remaining.isEmpty
}

@Suite("Replay cases: timeline")
struct ReplayCaseTests {
    @Test func casesAreFound() {
        #expect(ReplayCases.loaded.problems.isEmpty, "\(ReplayCases.loaded.problems)")
        #expect(!ReplayCases.loaded.cases.isEmpty, "no timeline replay cases under \(ReplayCases.root.path); set PAL_REPLAY_CASES")
    }

    @Test(arguments: ReplayCases.loaded.cases)
    func replays(_ replayCase: ReplayCase) throws {
        var replay = Replay()
        for step in replayCase.steps { try replay.run(step) }
        for failure in replay.failures { Issue.record("\(replayCase.id): \(failure)") }

        if replayCase.expect.cardStays == true {
            guard let first = replay.frames.firstIndex(where: { $0.contains("card") }) else {
                Issue.record("\(replayCase.id): no frame painted a card")
                return
            }
            for index in first..<replay.frames.count where !replay.frames[index].contains("card") {
                Issue.record("replay red: \(replayCase.id): the card vanished at frame \(index): \(replay.frames[index])")
            }
        }
        if let wanted = replayCase.expect.finalContains {
            let final = replay.frames.last ?? []
            if !isSubsequence(wanted, of: final) {
                Issue.record("replay red: \(replayCase.id): final frame \(final) lacks \(wanted) in order")
            }
        }
    }
}
