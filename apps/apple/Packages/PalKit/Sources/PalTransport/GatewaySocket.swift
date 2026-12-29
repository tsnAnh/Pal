import Foundation
import PalDiagnostics
import PalProtocol
import Synchronization

actor GatewaySocket {
    static let maximumMessageBytes = 64 * 1024 * 1024

    nonisolated let events = Broadcast<GatewayEvent>()
    nonisolated let serverRequests = Broadcast<RPCRequest>()
    nonisolated let faults: FaultStore?
    nonisolated let requestTimeout: Duration
    private nonisolated let idleGrace: Duration
    nonisolated let frameTap: FrameTap?
    let session: URLSession
    let task: URLSessionWebSocketTask
    let observer: SocketObserver
    let diagnostics: Diagnostics
    private var nextID = 1
    var pending: [Int: CheckedContinuation<JSONValue, any Error>] = [:]
    var readyWaiter: CheckedContinuation<GatewayEvent, any Error>?
    var readyEvent: GatewayEvent?
    var receiveTask: Task<Void, Never>?
    private var leases = 0
    private var anchored = false
    private var idleClose: Task<Void, Never>?
    private nonisolated let closure = Mutex<GatewayCloseReason?>(nil)
    private nonisolated let sendFailure = Mutex(false)
    private nonisolated let negotiated = Mutex<JSONValue?>(nil)
    private nonisolated let clarifyBatch = Mutex<Bool?>(nil)

    private init(
        session: URLSession,
        task: URLSessionWebSocketTask,
        observer: SocketObserver,
        diagnostics: Diagnostics,
        requestTimeout: Duration,
        idleGrace: Duration,
        frameTap: FrameTap?,
        faults: FaultStore?
    ) {
        self.idleGrace = idleGrace
        self.frameTap = frameTap
        self.session = session
        self.task = task
        self.observer = observer
        self.diagnostics = diagnostics
        self.requestTimeout = requestTimeout
        self.faults = faults
    }

    static func text(of data: Data) -> String {
        String(bytes: data, encoding: .utf8) ?? ""
    }

    nonisolated var closeReason: GatewayCloseReason? { closure.withLock { $0 } }

    private static let sendFailureGrace = Duration.seconds(2)

    nonisolated var isUsable: Bool { closeReason == nil && !sendFailure.withLock { $0 } }

    nonisolated var negotiatedRuntime: JSONValue? { negotiated.withLock { $0 } }

    nonisolated func recordNegotiatedRuntime(_ description: JSONValue) {
        negotiated.withLock { $0 = description }
    }

    nonisolated var negotiatedClarifyBatch: Bool? { clarifyBatch.withLock { $0 } }

    nonisolated func recordClarifyBatch(_ supported: Bool) {
        clarifyBatch.withLock { $0 = supported }
    }

    static func dial(
        url: URL,
        ticket: String,
        options: GatewayDialOptions,
        diagnostics: Diagnostics,
        firstLease: (GatewaySocket) -> GatewayConnection
    ) async throws -> GatewayConnection {
        let observer = SocketObserver()
        let configuration = URLSessionConfiguration.ephemeral
        configuration.httpCookieStorage = nil
        configuration.httpShouldSetCookies = false
        configuration.urlCache = nil
        let session = URLSession(configuration: configuration, delegate: observer, delegateQueue: nil)
        let task = session.webSocketTask(
            with: url, protocols: [GatewayConnection.subprotocol, GatewayConnection.ticketSubprotocolPrefix + ticket]
        )
        task.maximumMessageSize = maximumMessageBytes
        let socket = GatewaySocket(
            session: session,
            task: task,
            observer: observer,
            diagnostics: diagnostics,
            requestTimeout: options.requestTimeout,
            idleGrace: options.idleGrace,
            frameTap: options.frameTap,
            faults: options.faults
        )
        let connection = firstLease(socket)
        await socket.attach()
        diagnostics.info("ws", "dialing \(Diagnostics.describe(url))")
        task.resume()
        await socket.startReceiving()
        do {
            let ready = try await socket.awaitReady(window: options.readyTimeout, ceiling: options.readyCeiling, clock: options.clock)
            guard await observer.negotiatedProtocol(for: task) == GatewayConnection.subprotocol else {
                throw GatewayTransportError.subprotocolNotNegotiated
            }
            diagnostics.info("ws", "connected; \(ready.type) received, subprotocol \(GatewayConnection.subprotocol)")
            return connection
        } catch {
            diagnostics.warning("ws", "dial failed: \(Diagnostics.describe(error))")
            await connection.close()
            throw error
        }
    }

    @discardableResult
    func attach() -> Bool {
        guard isUsable else { return false }
        idleClose?.cancel()
        idleClose = nil
        leases += 1
        return true
    }

    func release() {
        leases = max(0, leases - 1)
        if leases == 0 {
            close()
        } else if anchored, leases == 1 {
            scheduleIdleClose()
        }
    }

    func anchor() {
        anchored = true
        if leases <= 1 { scheduleIdleClose() }
    }

    private func scheduleIdleClose() {
        idleClose?.cancel()
        idleClose = Task {
            try? await Task.sleep(for: idleGrace)
            guard !Task.isCancelled else { return }
            self.closeIfIdle()
        }
    }

    private func closeIfIdle() {
        if anchored, leases <= 1 { close() }
    }

    func send(_ method: String, params: JSONValue?, timeout: Duration?, trace: TraceID) async throws -> JSONValue {
        if let closeReason { throw GatewayTransportError.closed(closeReason) }
        let id = nextID
        nextID += 1
        let frame: String
        do {
            let data = try RPCCodec.encode(RPCRequest(id: .int(id), method: method, params: params, trace: trace))
            frame = Self.text(of: data)
        } catch {
            throw GatewayTransportError.encoding
        }
        let limit = timeout ?? requestTimeout
        return try await withTaskCancellationHandler {
            try await withCheckedThrowingContinuation { continuation in
                pending[id] = continuation
                Task { await self.transmit(frame, id: id) }
                Task {
                    try? await Task.sleep(for: limit)
                    self.expire(id)
                }
            }
        } onCancel: {
            Task { await self.fail(id, with: CancellationError()) }
        }
    }

    func respond(to id: RPCID, result: JSONValue) {
        sendResponse(RPCResponse(id: id, result: result))
    }

    func reject(_ id: RPCID, code: Int, message: String) {
        sendResponse(RPCResponse(id: id, error: RPCError(code: code, message: message)))
    }

    func close() {
        guard closeReason == nil else { return }
        task.cancel(with: .normalClosure, reason: nil)
        terminate(.normal)
    }

    func abort() {
        guard closeReason == nil else { return }
        task.cancel()
        terminate(.lost)
    }

    private func sendResponse(_ response: RPCResponse) {
        guard closeReason == nil, let data = try? RPCCodec.encode(response) else { return }
        let frame = Self.text(of: data)
        frameTap?(.outbound, frame)
        Task { try? await task.send(.string(frame)) }
    }

    private func transmit(_ frame: String, id: Int) async {
        frameTap?(.outbound, frame)
        do {
            try await task.send(.string(frame))
        } catch {
            sendFailed(id)
        }
    }

    func sendFailed(_ id: Int) {
        sendFailure.withLock { $0 = true }
        fail(id, with: GatewayTransportError.closed(closeReason ?? .lost))
        Task {
            try? await Task.sleep(for: Self.sendFailureGrace)
            abort()
        }
    }

    private func expire(_ id: Int) {
        fail(id, with: GatewayTransportError.timedOut)
    }

    private func fail(_ id: Int, with error: any Error) {
        pending.removeValue(forKey: id)?.resume(throwing: error)
    }

    func terminate(_ reason: GatewayCloseReason) {
        closure.withLock { $0 = reason }
        idleClose?.cancel()
        receiveTask?.cancel()
        readyWaiter?.resume(throwing: GatewayTransportError.closed(reason))
        readyWaiter = nil
        let outstanding = pending
        pending.removeAll()
        for continuation in outstanding.values {
            continuation.resume(throwing: GatewayTransportError.closed(reason))
        }
        events.finish()
        serverRequests.finish()
        session.finishTasksAndInvalidate()
    }
}
