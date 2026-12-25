import CoreGraphics
import CoreText
import Foundation
import ImageIO
import PalBlackBox
import PalProtocol
import PalReport
import PalTransport
import Synchronization
import UniformTypeIdentifiers

@testable import Pal

enum ReportPlant {
    static let token = "sk-test-0000000000000000FAKE"
    static let chatLine = "FAKE-CHAT-LINE-ALPHA"
    static let marker = "VISIBLE-MARKER"
    static let scope = "bot-a"
}

final class ReportTestClock: Sendable {
    private let nanos = Mutex<UInt64>(1_000_000_000)

    var clock: BlackBox.Clock { { [self] in nanos.withLock { $0 } } }

    func advance(_ ms: Int) { nanos.withLock { $0 += UInt64(ms) * 1_000_000 } }
}

enum ReportPlantedBox {
    static func snapshot(extraConnections: Int = 0) -> BlackBoxSnapshot {
        let time = ReportTestClock()
        let recorder = BlackBox(clock: time.clock)
        let box = recorder.scoped(to: ReportPlant.scope)
        box.connection(.live)
        time.advance(1_000)
        box.send(key: "submit-1", text: "please store \(ReportPlant.token) somewhere")
        time.advance(500)
        box.row(.drawn, key: "row-1", kind: .user, submission: "submit-1", text: ReportPlant.chatLine)
        time.advance(700)
        box.server(name: "message.complete", key: "seq:4", text: "reply with FAKE-CHAT-LINE-BETA")
        for _ in 0..<extraConnections {
            time.advance(100)
            box.connection(.detached)
        }
        time.advance(2_000)
        return recorder.snapshot()
    }
}

final class ReportTestGateway: Sendable {
    enum Send: Sendable {
        case accept(Int)
        case offline
        case refuse(String)
    }

    enum Status: Sendable {
        case notFound
        case found(state: String)
        case notOwner
        case unsupported
        case offline
    }

    private struct State {
        var send = Send.accept(1)
        var status = Status.notFound
        var calls: [(method: String, params: JSONValue)] = []
    }

    private let state = Mutex(State())

    func set(send: Send? = nil, status: Status? = nil) {
        state.withLock {
            if let send { $0.send = send }
            if let status { $0.status = status }
        }
    }

    func calls(_ method: String) -> [JSONValue] {
        state.withLock { $0.calls.filter { $0.method == method }.map(\.params) }
    }

    var call: ReportOutbox.Call {
        { [self] method, params in
            let (send, status) = state.withLock { state -> (Send, Status) in
                state.calls.append((method, params))
                return (state.send, state.status)
            }
            if method == OutgoingReport.sendMethod {
                switch send {
                case .accept(let number): return ["report": .int(number)]
                case .offline: throw GatewayTransportError.closed(.lost)
                case .refuse(let reason): throw GatewayTransportError.rpc(RPCError(code: 4000, message: reason, data: ["reason": .string(reason)]))
                }
            }
            switch status {
            case .notFound: throw GatewayTransportError.rpc(RPCError(code: 4404, message: "No such report", data: ["reason": "not_found"]))
            case .found(let state): return ["report": 7, "state": .string(state), "joined": 0, "received_at": .double(1_800_000_000)]
            case .notOwner: throw GatewayTransportError.rpc(RPCError(code: 4403, message: "Owner only", data: ["reason": "owner_only"]))
            case .unsupported: throw GatewayTransportError.rpc(RPCError(code: -32601, message: "Method not found", data: nil))
            case .offline: throw GatewayTransportError.closed(.lost)
            }
        }
    }
}

enum ReportTestImage {
    static let size = CGSize(width: 1_400, height: 480)

    static func capture(
        maskRects: [CGRect], hasTranscript: Bool, onChatRoute: Bool, scale: CGFloat = 1
    ) -> ReportScreenCapture {
        ReportScreenCapture(image: render(), scale: scale, maskRects: maskRects, hasTranscript: hasTranscript, onChatRoute: onChatRoute)
    }

    static var upperRegion: CGRect { CGRect(x: 0, y: 0, width: size.width, height: 300) }

    private static func render() -> CGImage {
        let context = CGContext(
            data: nil, width: Int(size.width), height: Int(size.height), bitsPerComponent: 8, bytesPerRow: Int(size.width) * 4,
            space: CGColorSpace(name: CGColorSpace.sRGB)!, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue
        )!
        context.setFillColor(CGColor(red: 1, green: 1, blue: 1, alpha: 1))
        context.fill(CGRect(origin: .zero, size: size))
        context.setFillColor(CGColor(red: 0, green: 0, blue: 0, alpha: 1))
        let font = CTFontCreateWithName("Helvetica-Bold" as CFString, 64, nil)
        for (text, baseline) in [(ReportPlant.chatLine, 380.0), (ReportPlant.token, 260.0), (ReportPlant.marker, 60.0)] {
            let attributes: [CFString: Any] = [kCTFontAttributeName: font, kCTForegroundColorFromContextAttributeName: true]
            let line = CTLineCreateWithAttributedString(CFAttributedStringCreate(nil, text as CFString, attributes as CFDictionary)!)
            context.textPosition = CGPoint(x: 40, y: baseline)
            CTLineDraw(line, context)
        }
        return context.makeImage()!
    }

    enum Band {
        case chatLine
        case token
        case marker

        var fractions: ClosedRange<Double> {
            switch self {
            case .chatLine: 30.0 / 480...130.0 / 480
            case .token: 150.0 / 480...260.0 / 480
            case .marker: 350.0 / 480...470.0 / 480
            }
        }
    }

    struct Unreadable: Error {}

    static func hasInk(_ data: Data, in band: Band) throws -> Bool {
        guard let source = CGImageSourceCreateWithData(data as CFData, nil), let image = CGImageSourceCreateImageAtIndex(source, 0, nil),
            let context = CGContext(
                data: nil, width: image.width, height: image.height, bitsPerComponent: 8, bytesPerRow: image.width * 4,
                space: CGColorSpace(name: CGColorSpace.sRGB)!, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue
            ), let base = context.data
        else { throw Unreadable() }
        context.draw(image, in: CGRect(x: 0, y: 0, width: image.width, height: image.height))
        let pixels = base.assumingMemoryBound(to: UInt8.self)
        let rows = Int(band.fractions.lowerBound * Double(image.height))..<Int(band.fractions.upperBound * Double(image.height))
        return rows.contains { row in
            (0..<image.width).contains { column in
                let offset = (row * image.width + column) * 4
                return max(pixels[offset], pixels[offset + 1], pixels[offset + 2]) < 100
            }
        }
    }
}

@MainActor
final class ReportHarness {
    let gateway = ReportTestGateway()
    let directory: URL
    let defaults: UserDefaults
    private let suite = "pal-report-tests-\(UUID().uuidString)"
    var account: String? = "https://pal.example.test|owner-name"
    var live = true
    var build = "100.1"
    var staged = false
    var capture: ReportScreenCapture?
    var chatScope: String? = ReportPlant.scope
    var snapshot = ReportPlantedBox.snapshot()
    var saved: BlackBoxSnapshot?
    var bannerLifetime = Duration.seconds(30)
    var refreshInterval = Duration.seconds(60)
    var retryInterval = Duration.seconds(60)
    private(set) var centers: [ReportCenter] = []

    init() {
        directory = FileManager.default.temporaryDirectory.appendingPathComponent("pal-report-center-\(UUID().uuidString)")
        defaults = UserDefaults(suiteName: suite) ?? .standard
    }

    var environment: ReportEnvironment {
        let snapshot = snapshot
        let saved = saved
        return ReportEnvironment(
            account: { [unowned self] in account },
            isLive: { [unowned self] in live },
            call: gateway.call,
            capture: { [unowned self] in capture },
            chatScope: { [unowned self] in chatScope },
            snapshot: { snapshot },
            savedSnapshot: { saved },
            device: { "Test Phone 99, TestOS 1" },
            appVersion: "1.4",
            runningBuild: { [unowned self] in build },
            directory: directory,
            defaults: defaults,
            now: { Date(timeIntervalSince1970: 1_800_000_000) },
            pause: { try await Task.sleep(for: $0) },
            bannerLifetime: bannerLifetime,
            refreshInterval: refreshInterval,
            retryInterval: retryInterval
        )
    }

    func makeCenter() -> ReportCenter {
        let center = ReportCenter(environment: environment)
        center.updateStaged = { [unowned self] in staged }
        centers.append(center)
        return center
    }

    func ownerCenter() async -> ReportCenter {
        let center = makeCenter()
        await center.refresh()
        return center
    }

    var storedText: String {
        guard let walker = FileManager.default.enumerator(at: directory, includingPropertiesForKeys: [.isRegularFileKey]) else { return "" }
        var text = ""
        for case let url as URL in walker where (try? url.resourceValues(forKeys: [.isRegularFileKey]).isRegularFile) == true {
            text += url.path + "\n" + ((try? Data(contentsOf: url)).flatMap { String(bytes: $0, encoding: .utf8) } ?? "")
        }
        return text
    }

    func sentParams() -> [JSONValue] { gateway.calls(OutgoingReport.sendMethod) }

    static func run(_ body: (ReportHarness) async throws -> Void) async throws {
        let harness = ReportHarness()
        func settle() async {
            for center in harness.centers { center.sheet = nil }
            try? await Task.sleep(for: .milliseconds(40))
            try? FileManager.default.removeItem(at: harness.directory)
            UserDefaults.standard.removePersistentDomain(forName: harness.suite)
        }
        do {
            try await body(harness)
        } catch {
            await settle()
            throw error
        }
        await settle()
    }

    static func json(_ value: JSONValue) -> String {
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.sortedKeys]
        return (try? encoder.encode(value)).flatMap { String(bytes: $0, encoding: .utf8) } ?? ""
    }

    static func eventually(timeout: Duration = .seconds(3), _ condition: @MainActor () -> Bool) async -> Bool {
        let deadline = ContinuousClock.now + timeout
        while ContinuousClock.now < deadline {
            if condition() { return true }
            try? await Task.sleep(for: .milliseconds(10))
        }
        return condition()
    }
}
