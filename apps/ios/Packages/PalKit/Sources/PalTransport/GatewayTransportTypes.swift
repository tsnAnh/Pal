import Foundation
import PalDiagnostics
import PalProtocol
import Synchronization

public enum GatewayTransportError: Error, Sendable, Equatable {
    case handshakeRejected(status: Int)
    case subprotocolNotNegotiated
    case unexpectedFirstFrame
    case timedOut
    case closed(GatewayCloseReason)
    case encoding
    case rpc(RPCError)
}

extension GatewayTransportError: DiagnosticSummarizing {
    public var diagnosticSummary: String {
        switch self {
        case .handshakeRejected(let status): "GatewayTransportError.handshakeRejected status=\(status)"
        case .subprotocolNotNegotiated: "GatewayTransportError.subprotocolNotNegotiated"
        case .unexpectedFirstFrame: "GatewayTransportError.unexpectedFirstFrame"
        case .timedOut: "GatewayTransportError.timedOut"
        case .closed(let reason): "GatewayTransportError.closed reason=\(reason)"
        case .encoding: "GatewayTransportError.encoding"
        case .rpc(let error): error.diagnosticSummary
        }
    }
}

public enum GatewayCloseReason: Sendable, Equatable {
    case normal
    case unauthorized
    case forbidden
    case tryAgainLater
    case other(Int)
    case lost

    init(code: Int?) {
        switch code {
        case nil: self = .lost
        case 1000?, 1001?: self = .normal
        case 4401?: self = .unauthorized
        case 4403?: self = .forbidden
        case 1013?: self = .tryAgainLater
        case let code?: self = .other(code)
        }
    }
}

public enum FrameDirection: String, Sendable {
    case outbound
    case inbound
}

public typealias FrameTap = @Sendable (FrameDirection, String) -> Void

public struct GatewayDialOptions: Sendable {
    public var readyTimeout: Duration
    public var readyCeiling: Duration
    public var requestTimeout: Duration
    public var idleGrace: Duration
    public var frameTap: FrameTap?
    public var faults: FaultStore?
    public var clock: any Clock<Duration>

    public init(
        readyTimeout: Duration = .seconds(15),
        readyCeiling: Duration = .seconds(60),
        requestTimeout: Duration = .seconds(30),
        idleGrace: Duration = .seconds(30),
        frameTap: FrameTap? = nil,
        faults: FaultStore? = nil,
        clock: any Clock<Duration> = ContinuousClock()
    ) {
        self.readyTimeout = readyTimeout
        self.readyCeiling = max(readyCeiling, readyTimeout)
        self.requestTimeout = requestTimeout
        self.idleGrace = idleGrace
        self.frameTap = frameTap
        self.faults = faults
        self.clock = clock
    }
}

final class SocketObserver: NSObject, URLSessionWebSocketDelegate, URLSessionTaskDelegate, @unchecked Sendable {
    struct State {
        var negotiatedProtocol: String?
        var closeCode: Int?
        var opened = false
    }

    let state = Mutex(State())

    func negotiatedProtocol(for task: URLSessionWebSocketTask) async -> String? {
        if let header = (task.response as? HTTPURLResponse)?.value(forHTTPHeaderField: "Sec-WebSocket-Protocol") {
            return header.split(separator: ",").first.map { $0.trimmingCharacters(in: .whitespaces) }
        }
        let deadline = ContinuousClock.now + .seconds(2)
        while ContinuousClock.now < deadline {
            let snapshot = state.withLock { $0 }
            if snapshot.opened { return snapshot.negotiatedProtocol }
            try? await Task.sleep(for: .milliseconds(5))
        }
        return state.withLock { $0.negotiatedProtocol }
    }

    func urlSession(
        _ session: URLSession,
        webSocketTask: URLSessionWebSocketTask,
        didOpenWithProtocol protocol: String?
    ) {
        state.withLock {
            $0.negotiatedProtocol = `protocol`
            $0.opened = true
        }
    }

    func urlSession(
        _ session: URLSession,
        webSocketTask: URLSessionWebSocketTask,
        didCloseWith closeCode: URLSessionWebSocketTask.CloseCode,
        reason: Data?
    ) {
        state.withLock { $0.closeCode = closeCode.rawValue }
    }

    func urlSession(
        _ session: URLSession,
        task: URLSessionTask,
        willPerformHTTPRedirection response: HTTPURLResponse,
        newRequest request: URLRequest
    ) async -> URLRequest? {
        nil
    }
}

final class Broadcast<Element: Sendable>: Sendable {
    private struct State {
        var subscribers: [UUID: AsyncStream<Element>.Continuation] = [:]
        var finished = false
    }

    private let state = Mutex(State())

    func subscribe(buffering: AsyncStream<Element>.Continuation.BufferingPolicy) -> (stream: AsyncStream<Element>, id: UUID) {
        let (stream, continuation) = AsyncStream.makeStream(of: Element.self, bufferingPolicy: buffering)
        let id = UUID()
        let accepted = state.withLock { state -> Bool in
            guard !state.finished else { return false }
            state.subscribers[id] = continuation
            return true
        }
        if accepted {
            continuation.onTermination = { [weak self] _ in self?.drop(id) }
        } else {
            continuation.finish()
        }
        return (stream, id)
    }

    func yield(_ element: Element) {
        let targets = state.withLock { Array($0.subscribers.values) }
        for target in targets { target.yield(element) }
    }

    func unsubscribe(_ id: UUID) {
        let continuation = state.withLock { $0.subscribers.removeValue(forKey: id) }
        continuation?.finish()
    }

    func finish() {
        let targets = state.withLock { state -> [AsyncStream<Element>.Continuation] in
            state.finished = true
            defer { state.subscribers.removeAll() }
            return Array(state.subscribers.values)
        }
        for target in targets { target.finish() }
    }

    private func drop(_ id: UUID) {
        state.withLock { _ = $0.subscribers.removeValue(forKey: id) }
    }
}
