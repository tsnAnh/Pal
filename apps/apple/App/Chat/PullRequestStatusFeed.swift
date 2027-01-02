import Observation
import PalBotProfile
import PalProtocol
import SwiftUI

@MainActor
@Observable
final class PullRequestStatusFeed {
    let model: PullRequestStatusModel
    private let signals: @Sendable () -> AsyncStream<PullRequestStatusSignal>

    init(model: PullRequestStatusModel, signals: @escaping @Sendable () -> AsyncStream<PullRequestStatusSignal>) {
        self.model = model
        self.signals = signals
    }

    convenience init(botName: String, connection: ConnectionModel) {
        let gateway = BotsGateway { method, params in
            try await connection.rpc(method, params, recordingFaults: method != PullRequestWire.listMethod)
        }
        let client = PullRequestStatusClient(service: PullRequestStatusService(gateway: gateway), profile: botName)
        self.init(model: PullRequestStatusModel(profile: botName, client: client)) {
            Self.signals(botName: botName, connection: connection)
        }
    }

    func run(sessionID: String?) async {
        guard let sessionID, !sessionID.isEmpty else { return }
        model.follow(sessionID: sessionID)
        await model.run(signals())
    }

    private nonisolated static func signals(botName: String, connection: ConnectionModel) -> AsyncStream<PullRequestStatusSignal> {
        let source: AsyncStream<ProfileEvents.Signal<PullRequestStatusChangedPayload>> = ProfileEvents.signals(
            of: PullRequestWire.changedEvent, botName: botName
        ) { await connection.client }
        return AsyncStream { continuation in
            let task = Task {
                for await signal in source {
                    switch signal {
                    case .connected: continuation.yield(.connected)
                    case .payload(let payload): continuation.yield(.changed(payload))
                    case .disconnected: continuation.yield(.disconnected)
                    }
                }
                continuation.finish()
            }
            continuation.onTermination = { _ in task.cancel() }
        }
    }
}

struct PullRequestStatusFollowing: ViewModifier {
    let model: ChatModel
    let feed: PullRequestStatusFeed

    @Environment(PullRequestInspection.self) private var inspection: PullRequestInspection?

    func body(content: Content) -> some View {
        let sessionID = model.snapshot?.sessionID
        content
            .task(id: sessionID) { await feed.run(sessionID: sessionID) }
            .onChange(of: sessionID) { inspection?.close(for: feed.model) }
            .onDisappear { inspection?.close(for: feed.model) }
    }
}
