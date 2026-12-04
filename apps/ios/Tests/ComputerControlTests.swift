#if os(macOS)
import Foundation
import PalBotProfile
import PalProtocol
import PalRFB
import Synchronization
import Testing

@testable import Pal

private let pendingAsk: JSONValue = .double(9)

private final class ComputerHost: Sendable {
    private let log = Mutex<[(method: String, params: [String: JSONValue])]>([])

    var leaseCalls: [String] {
        log.withLock { $0.map(\.method).filter { $0.hasPrefix("display.lease.") } }
    }

    func params(of method: String) -> [String: JSONValue]? {
        log.withLock { $0.last { $0.method == method }?.params }
    }

    var service: ComputerService {
        ComputerService(gateway: BotsGateway { [self] method, params in
            log.withLock { $0.append((method, params?.objectValue ?? [:])) }
            let held = method == "display.lease.acquire"
            let lease: JSONValue = .object([
                "holder": .string(held ? "human" : "agent"),
                "viewer_hash": held ? .string("4c94485e0c21") : .null,
                "ask": .string("Sign in to Example"),
                "ask_at": pendingAsk,
            ])
            return .object([
                "supported": .bool(true), "installed": .bool(true), "running": .bool(true), "lease": lease,
                "ticket": .string("ticket"), "path": .string("/api/display/ws"), "viewer_id": .string("v"),
            ])
        })
    }
}

private final class ReadyScreen: RFBTransport {
    private let inbox: AsyncStream<Data>
    private let feed: AsyncStream<Data>.Continuation

    init() {
        (inbox, feed) = AsyncStream.makeStream()
        let security: [UInt8] = [1, 1, 0, 0, 0, 0]
        let size: [UInt8] = [0, 100, 0, 50]
        let name: [UInt8] = [0, 0, 0, 0]
        feed.yield(Data(Array("RFB 003.008\n".utf8) + security + size + RFBPixelFormat.bgrx.encoded + name))
    }

    func send(_ data: Data) async throws {}

    func receive() async throws -> Data {
        for await data in inbox { return data }
        throw RFBTransportError.closed(code: 1000)
    }

    func close() async { feed.finish() }
}

@MainActor
@Suite("Computer control")
struct ComputerControlTests {
    private static func whileLive(_ host: ComputerHost, _ body: (ComputerModel) async -> Void) async throws {
        let model = ComputerModel(botName: "cho-ua", service: host.service, openStream: { _ in ReadyScreen() })
        let running = Task { await model.run() }
        for _ in 0..<250 where model.phase != .live { try await Task.sleep(for: .milliseconds(20)) }
        try #require(model.phase == .live)
        try await Task.sleep(for: .milliseconds(200))
        await body(model)
        running.cancel()
        await running.value
    }

    @Test("opening the computer only watches, even while the bot has a request waiting")
    func openingWatches() async throws {
        let host = ComputerHost()
        try await Self.whileLive(host) { model in
            #expect(!model.hasControl)
            #expect(host.leaseCalls.isEmpty)
        }
    }

    @Test("taking control and finishing answers the waiting request; teaching leaves it waiting")
    func finishingAnswersTheRequest() async throws {
        let host = ComputerHost()
        try await Self.whileLive(host) { model in
            await model.takeControl()
            #expect(model.hasControl)
            await model.handBack()
            #expect(host.params(of: "display.lease.resolve")?["ask_at"] == pendingAsk)
        }
        let taught = ComputerHost()
        try await Self.whileLive(taught) { model in
            _ = await model.controlForTeaching()
            await model.handBack()
            #expect(taught.leaseCalls == ["display.lease.acquire", "display.lease.release"])
        }
    }
}
#endif
