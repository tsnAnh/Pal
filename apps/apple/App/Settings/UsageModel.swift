import Observation
import PalProtocol
import PalSettings

@MainActor
@Observable
final class UsageModel {
    private(set) var state: Loadable<UsageOverview> = .loading
    private(set) var refreshFailure: String?
    private(set) var isRefreshing = false

    private let surfaces: SurfaceCache

    init(surfaces: SurfaceCache) {
        self.surfaces = surfaces
    }

    static let surfaceKey = SurfaceKey.screen("usage")

    func load(api: SettingsAPI) async {
        if state.value == nil, let cached = await surfaces.value(UsageOverview.self, Self.surfaceKey), state.value == nil {
            state = .loaded(cached)
        }
        if state.value == nil { await read(api: api, refresh: false) }
        await refresh(api: api)
    }

    func refresh(api: SettingsAPI) async {
        isRefreshing = true
        defer { isRefreshing = false }
        await read(api: api, refresh: true)
    }

    private func read(api: SettingsAPI, refresh: Bool) async {
        do {
            let subscriptions = try await api.subscriptions(refresh: refresh)
            let overview = UsageOverview(subscriptions)
            state = .loaded(overview)
            refreshFailure = nil
            surfaces.persist(overview, Self.surfaceKey)
        } catch is CancellationError {
            return
        } catch {
            let message = SettingsFailure(error).message
            if state.value == nil { state = .failed(message) } else { refreshFailure = message }
        }
    }
}
