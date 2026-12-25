import Foundation
import PalBlackBox
import PalProtocol
import PalTransport
import Synchronization

@testable import PalReport

enum ReportFixtures {
    static let token = "sk-test-0000000000000000FAKE"
    static let chatLine = "FAKE-CHAT-LINE-ALPHA"
    static let scope = "bot-a"
    static let context = ReportContext(device: "Test Phone 99", appVersion: "1.4", build: "261222.0833", accountID: "account-one")

    static func chatSnapshot() -> BlackBoxSnapshot {
        let run = BlackBoxScenario()
        let box = run.box.scoped(to: scope)
        run.box.connection(.live)
        run.at(1_000)
        box.send(key: "submit-1", text: "please store \(token) somewhere")
        run.at(500)
        box.row(.drawn, key: "row-1", kind: .user, submission: "submit-1", text: chatLine)
        run.at(700)
        box.server(name: "message.complete", key: "seq:4", text: "reply with FAKE-CHAT-LINE-BETA")
        run.at(300)
        box.row(.drawn, key: "row-2", kind: .assistant, text: "reply with FAKE-CHAT-LINE-BETA")
        run.at(2_000)
        return run.box.snapshot()
    }

    static func make(
        _ draft: ReportDraft = ReportDraft(),
        snapshot: BlackBoxSnapshot? = nil,
        screenshot: Data? = nil,
        key: String = ReportBuilder.newKey(),
        accountID: String = "account-one"
    ) throws -> OutgoingReport {
        var context = context
        context.accountID = accountID
        return try ReportBuilder.make(
            draft: draft, snapshot: snapshot ?? chatSnapshot(), screenshot: screenshot, context: context,
            now: Date(timeIntervalSince1970: 1_800_000_000), key: key
        )
    }

    static func json(_ value: JSONValue) throws -> String {
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.sortedKeys]
        return String(bytes: try encoder.encode(value), encoding: .utf8) ?? ""
    }

    static func temporaryDirectory() throws -> URL {
        let url = FileManager.default.temporaryDirectory.appendingPathComponent("pal-report-\(UUID().uuidString)")
        try FileManager.default.createDirectory(at: url, withIntermediateDirectories: true)
        return url
    }

    static func allFileText(in directory: URL) -> String {
        guard let walker = FileManager.default.enumerator(at: directory, includingPropertiesForKeys: [.isRegularFileKey]) else { return "" }
        var text = ""
        for case let url as URL in walker where (try? url.resourceValues(forKeys: [.isRegularFileKey]).isRegularFile) == true {
            text += (try? Data(contentsOf: url)).flatMap { String(bytes: $0, encoding: .utf8) } ?? ""
        }
        return text
    }
}

enum OutboxHarness {
    static func report(
        key: String = ReportBuilder.newKey(), account: String = "account-one", chat: String? = nil,
        createdAt: Date = Date(timeIntervalSince1970: 1_800_000_000)
    ) -> OutgoingReport {
        OutgoingReport(
            key: key, createdAt: createdAt, accountID: account, sentence: "the list went blank", device: "Test Phone", appVersion: "1.4",
            build: "261222.0833", blackBoxBody: "HEAVY-BODY-MARKER", chat: chat, screenshot: Data([0x89, 0x50, 0x4E, 0x47, 9, 9, 9, 9]), problem: nil
        )
    }

    static func outbox(
        _ directory: URL, _ gateway: ReportFakeGateway, account: String = "account-one", clock: ReportClock = ReportClock()
    ) -> ReportOutbox {
        ReportOutbox(directory: directory, accountID: account, call: gateway.call, now: { clock.now })
    }

    static func withDirectory(_ body: (URL) async throws -> Void) async throws {
        let directory = try ReportFixtures.temporaryDirectory()
        defer { try? FileManager.default.removeItem(at: directory) }
        try await body(directory)
    }
}

final class ReportFakeGateway: Sendable {
    enum Behavior: Sendable {
        case accept(Int)
        case offline
        case refuse(String)
        case notFound
        case status(state: String, joined: Int, receivedAt: Double)
    }

    private struct State {
        var behavior: Behavior = .offline
        var delayMs = 0
        var calls: [(method: String, params: JSONValue)] = []
    }

    private let state = Mutex(State())

    func set(_ behavior: Behavior, delayMs: Int = 0) {
        state.withLock {
            $0.behavior = behavior
            $0.delayMs = delayMs
        }
    }

    func calls(_ method: String) -> [JSONValue] {
        state.withLock { $0.calls.filter { $0.method == method }.map(\.params) }
    }

    var call: ReportOutbox.Call {
        { [self] method, params in
            let (behavior, delay) = state.withLock { state -> (Behavior, Int) in
                state.calls.append((method, params))
                return (state.behavior, state.delayMs)
            }
            if delay > 0 { try await Task.sleep(for: .milliseconds(delay)) }
            switch behavior {
            case .accept(let number): return ["report": .int(number)]
            case .offline: throw GatewayTransportError.closed(.lost)
            case .refuse(let reason): throw GatewayTransportError.rpc(RPCError(code: 4000, message: reason, data: ["reason": .string(reason)]))
            case .notFound: throw GatewayTransportError.rpc(RPCError(code: 4404, message: "No such report", data: ["reason": "not_found"]))
            case .status(let state, let joined, let receivedAt):
                return ["report": 7, "state": .string(state), "joined": .int(joined), "received_at": .double(receivedAt)]
            }
        }
    }
}

final class ReportClock: Sendable {
    private let value = Mutex(Date(timeIntervalSince1970: 1_800_000_000))
    var now: Date { value.withLock { $0 } }
    func advance(_ seconds: TimeInterval) { value.withLock { $0 = $0.addingTimeInterval(seconds) } }
}
