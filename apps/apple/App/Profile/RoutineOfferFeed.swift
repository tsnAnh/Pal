import PalBotProfile
import PalProtocol

@MainActor
final class RoutineOfferFeed {
    let model: RoutineOffersModel
    private let signals: @Sendable () -> AsyncStream<RoutineOfferSignal>

    init(model: RoutineOffersModel, signals: @escaping @Sendable () -> AsyncStream<RoutineOfferSignal>) {
        self.model = model
        self.signals = signals
    }

    convenience init(botName: String, connection: ConnectionModel) {
        let gateway = BotsGateway { method, params in
            try await connection.rpc(method, params, recordingFaults: method != RoutineOfferWire.listMethod)
        }
        let client = RoutineOfferClient(service: RoutineOfferService(gateway: gateway), profile: botName)
        self.init(model: RoutineOffersModel(botName: botName, client: client, cache: connection.surfaces)) {
            Self.signals(botName: botName, connection: connection)
        }
    }

    func run() async {
        await model.run(signals())
    }

    private nonisolated static func signals(botName: String, connection: ConnectionModel) -> AsyncStream<RoutineOfferSignal> {
        let source: AsyncStream<ProfileEvents.Signal<RoutineOffersChangedPayload>> = ProfileEvents.signals(
            of: RoutineOfferWire.changedEvent, botName: botName
        ) { await connection.client }
        return AsyncStream { continuation in
            let task = Task {
                for await signal in source {
                    switch signal {
                    case .connected: continuation.yield(.connected)
                    case .payload(let payload): continuation.yield(.changed(payload))
                    case .disconnected: break
                    }
                }
                continuation.finish()
            }
            continuation.onTermination = { _ in task.cancel() }
        }
    }
}
