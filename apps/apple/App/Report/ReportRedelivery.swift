import Foundation

@MainActor
final class ReportRedelivery {
    private var task: Task<Void, Never>?

    func arm(
        pending: Bool, after interval: Duration, pause: @escaping @Sendable (Duration) async throws -> Void,
        run: @escaping @MainActor () async -> Void
    ) {
        guard pending else { return cancel() }
        guard task == nil else { return }
        task = Task { [weak self] in
            try? await pause(interval)
            guard !Task.isCancelled, let self else { return }
            task = nil
            await run()
        }
    }

    func cancel() {
        task?.cancel()
        task = nil
    }
}

extension ReportCenter {
    func scheduleRedelivery() {
        let waiting = reports.contains { $0.delivery == .waiting }
        redelivery.arm(pending: waiting, after: environment.retryInterval, pause: environment.pause) { [weak self] in
            await self?.refresh()
        }
    }
}
