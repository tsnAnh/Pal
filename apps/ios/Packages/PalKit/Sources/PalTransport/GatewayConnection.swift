import Foundation
import PalDiagnostics
import PalProtocol
import Synchronization

public actor GatewayConnection {
    public static let subprotocol = "hermes-gateway-v1"
    public static let ticketSubprotocolPrefix = "hermes-gateway-ticket."

    public nonisolated let events: AsyncStream<GatewayEvent>
    public nonisolated let serverRequests: AsyncStream<RPCRequest>
    nonisolated let socket: GatewaySocket
    private let eventSubscription: UUID
    private let requestSubscription: UUID
    private nonisolated let releasedFlag = Mutex(false)

    init(socket: GatewaySocket, buffering: AsyncStream<GatewayEvent>.Continuation.BufferingPolicy) {
        self.socket = socket
        let eventFeed = socket.events.subscribe(buffering: buffering)
        let requestFeed = socket.serverRequests.subscribe(buffering: .unbounded)
        events = eventFeed.stream
        eventSubscription = eventFeed.id
        serverRequests = requestFeed.stream
        requestSubscription = requestFeed.id
    }

    public static func dial(
        url: URL,
        ticket: String,
        options: GatewayDialOptions = GatewayDialOptions(),
        diagnostics: Diagnostics = .silent
    ) async throws -> GatewayConnection {
        try await GatewaySocket.dial(url: url, ticket: ticket, options: options, diagnostics: diagnostics) {
            GatewayConnection(socket: $0, buffering: .unbounded)
        }
    }

    public func lease() async -> GatewayConnection? {
        guard await socket.attach() else { return nil }
        return GatewayConnection(socket: socket, buffering: .bufferingNewest(512))
    }

    public func anchor() async {
        await socket.anchor()
    }

    nonisolated var faults: FaultStore? { socket.faults }

    public nonisolated var isClosed: Bool { releasedFlag.withLock { $0 } || socket.closeReason != nil }

    public nonisolated var socketClosed: Bool { socket.closeReason != nil }

    func send(_ method: String, params: JSONValue?, timeout: Duration?, trace: TraceID) async throws -> JSONValue {
        if releasedFlag.withLock({ $0 }) { throw GatewayTransportError.closed(.normal) }
        return try await socket.send(method, params: params, timeout: timeout, trace: trace)
    }

    public nonisolated var negotiatedRuntime: JSONValue? { socket.negotiatedRuntime }

    public nonisolated func recordNegotiatedRuntime(_ description: JSONValue) {
        socket.recordNegotiatedRuntime(description)
    }

    public nonisolated var negotiatedClarifyBatch: Bool? { socket.negotiatedClarifyBatch }

    public nonisolated func recordClarifyBatch(_ supported: Bool) {
        socket.recordClarifyBatch(supported)
    }

    public func respond(to id: RPCID, result: JSONValue) async {
        guard !isClosed else { return }
        await socket.respond(to: id, result: result)
    }

    public func reject(_ id: RPCID, code: Int, message: String) async {
        guard !isClosed else { return }
        await socket.reject(id, code: code, message: message)
    }

    public func close() async {
        guard !releasedFlag.withLock({ let was = $0; $0 = true; return was }) else { return }
        socket.events.unsubscribe(eventSubscription)
        socket.serverRequests.unsubscribe(requestSubscription)
        await socket.release()
    }

    public func abort() async {
        releasedFlag.withLock { $0 = true }
        socket.events.unsubscribe(eventSubscription)
        socket.serverRequests.unsubscribe(requestSubscription)
        await socket.abort()
    }

    public func closeForEveryone() async {
        releasedFlag.withLock { $0 = true }
        await socket.close()
    }
}
