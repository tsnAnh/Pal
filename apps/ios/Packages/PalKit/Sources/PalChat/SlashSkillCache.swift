import Observation

@MainActor
@Observable
public final class SlashSkillCache {
    private var lists: [String: [SlashItem]] = [:]
    @ObservationIgnored private var inFlight: [String: Task<Bool, Never>] = [:]

    public init() {}

    public func items(for bot: String) -> [SlashItem] { lists[bot] ?? [] }

    @discardableResult
    public func refresh(bot: String, fetch: @escaping @Sendable () async throws -> [SlashItem]) async -> Bool {
        if let running = inFlight[bot] { return await running.value }
        let task = Task { @MainActor [weak self] () -> Bool in
            let fetched = try? await fetch()
            self?.inFlight[bot] = nil
            guard let fetched, let self, self.lists[bot] != fetched else { return false }
            self.lists[bot] = fetched
            return true
        }
        inFlight[bot] = task
        return await task.value
    }
}
