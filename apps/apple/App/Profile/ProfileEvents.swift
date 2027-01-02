import Foundation
import PalClient
import PalProtocol

enum ProfileEvents {
    enum Signal<Payload: Sendable>: Sendable {
        case connected
        case payload(Payload)
        case disconnected
    }

    private static let retryDelay = Duration.seconds(3)

    static func signals<Payload: Decodable & Sendable>(
        of eventType: String, botName: String, client: @escaping @Sendable () async -> PalClient?
    ) -> AsyncStream<Signal<Payload>> {
        AsyncStream { continuation in
            let task = Task {
                while !Task.isCancelled {
                    if let client = await client(), let gateway = try? await client.shared(profile: botName, reach: .passive) {
                        let events = gateway.events
                        continuation.yield(.connected)
                        for await event in events where event.type == eventType {
                            if let payload = try? event.payload?.decoded(as: Payload.self) { continuation.yield(.payload(payload)) }
                        }
                        await gateway.close()
                    }
                    continuation.yield(.disconnected)
                    try? await Task.sleep(for: retryDelay)
                }
                continuation.finish()
            }
            continuation.onTermination = { _ in task.cancel() }
        }
    }

    static func payloads<Payload: Decodable & Sendable>(
        of eventType: String, botName: String, client: @escaping @Sendable () async -> PalClient?
    ) -> AsyncStream<Payload> {
        let source: AsyncStream<Signal<Payload>> = signals(of: eventType, botName: botName, client: client)
        return AsyncStream { continuation in
            let task = Task {
                for await signal in source {
                    if case .payload(let payload) = signal { continuation.yield(payload) }
                }
                continuation.finish()
            }
            continuation.onTermination = { _ in task.cancel() }
        }
    }
}
