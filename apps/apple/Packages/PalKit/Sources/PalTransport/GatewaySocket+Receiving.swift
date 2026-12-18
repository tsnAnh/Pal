import Foundation
import PalDiagnostics
import PalProtocol
import Synchronization

extension GatewaySocket {
    func startReceiving() {
        receiveTask = Task { [task] in
            while !Task.isCancelled {
                do {
                    let message = try await task.receive()
                    let data: Data
                    switch message {
                    case .string(let text): data = Data(text.utf8)
                    case .data(let raw): data = raw
                    @unknown default: continue
                    }
                    self.handle(data)
                } catch {
                    self.receiveFailed()
                    return
                }
            }
        }
    }

    func handle(_ data: Data) {
        frameTap?(.inbound, Self.text(of: data))
        let message: RPCMessage
        do {
            message = try RPCCodec.decode(data)
        } catch {
            diagnostics.warning("ws", "dropped undecodable frame (\(data.count) bytes)")
            return
        }
        switch message {
        case .response(let response):
            guard case .int(let id)? = response.id, let continuation = pending.removeValue(forKey: id) else { return }
            if let error = response.error {
                diagnostics.log(.debug, "ws", "rpc refused: \(error.diagnosticSummary)", trace: error.trace?.rawValue)
                continuation.resume(throwing: GatewayTransportError.rpc(error))
            } else {
                continuation.resume(returning: response.result ?? .null)
            }
        case .notification(let notification):
            guard let event = GatewayEvent(notification: notification) else { return }
            if event.type == "gateway.ready", readyEvent == nil {
                readyEvent = event
                readyWaiter?.resume(returning: event)
                readyWaiter = nil
            } else if readyEvent == nil {
                readyWaiter?.resume(throwing: GatewayTransportError.unexpectedFirstFrame)
                readyWaiter = nil
                readyEvent = event
            }
            events.yield(event)
        case .request(let request):
            serverRequests.yield(request)
        }
    }

    func awaitReady(window: Duration, ceiling: Duration, clock: any Clock<Duration>) async throws -> GatewayEvent {
        if let readyEvent {
            guard readyEvent.type == "gateway.ready" else { throw GatewayTransportError.unexpectedFirstFrame }
            return readyEvent
        }
        return try await withCheckedThrowingContinuation { continuation in
            readyWaiter = continuation
            Task { await self.watchReady(window: window, ceiling: ceiling, clock: clock) }
        }
    }

    func watchReady<C: Clock>(window: Duration, ceiling: Duration, clock: C) async where C.Duration == Duration {
        let started = clock.now
        while true {
            try? await clock.sleep(for: window)
            guard readyWaiter != nil else { return }
            let withinCeiling = started.duration(to: clock.now) + window <= ceiling
            guard withinCeiling, observer.state.withLock({ $0.opened }), await answersPing(within: min(window, .seconds(5))) else {
                expireReady()
                return
            }
            diagnostics.info("ws", "ready frame still pending; the gateway answers pings, waiting")
        }
    }

    func answersPing(within limit: Duration) async -> Bool {
        let task = task
        return await withCheckedContinuation { (continuation: CheckedContinuation<Bool, Never>) in
            let answered = Mutex(false)
            @Sendable func finish(_ value: Bool) {
                let first = answered.withLock { done -> Bool in
                    defer { done = true }
                    return !done
                }
                if first { continuation.resume(returning: value) }
            }
            task.sendPing { error in finish(error == nil) }
            Task {
                try? await Task.sleep(for: limit)
                finish(false)
            }
        }
    }

    func expireReady() {
        guard let waiter = readyWaiter else { return }
        readyWaiter = nil
        waiter.resume(throwing: GatewayTransportError.timedOut)
    }

    func receiveFailed() {
        if closeReason != nil { return }
        let status = (task.response as? HTTPURLResponse)?.statusCode
        let opened = observer.state.withLock { $0.opened }
        let code = observer.state.withLock { $0.closeCode } ?? (task.closeCode == .invalid ? nil : task.closeCode.rawValue)
        let reason = GatewayCloseReason(code: code)
        if !opened, let status, status != 101 {
            readyWaiter?.resume(throwing: GatewayTransportError.handshakeRejected(status: status))
            readyWaiter = nil
        }
        diagnostics.info("ws", "connection ended (\(reason))")
        terminate(reason)
    }
}
