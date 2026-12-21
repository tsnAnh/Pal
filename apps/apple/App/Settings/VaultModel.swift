import PalProtocol
import PalSettings
import Observation

@MainActor
@Observable
final class VaultModel {
    private(set) var state: Loadable<[VaultEntry]> = .loading
    private(set) var isBusy = false
    var actionFailure: String?

    private let surfaces: SurfaceCache
    private let surfaceKey: SurfaceKey

    init(surfaces: SurfaceCache, profile: String? = nil) {
        self.surfaces = surfaces
        surfaceKey = profile.map { SurfaceKey.screen("vault", bot: $0) } ?? SurfaceKey.screen("vault")
        if let held = surfaces.remembered([VaultEntry].self, surfaceKey) { state = .loaded(held) }
    }

    func load(api: SettingsAPI, surfacingFailure: Bool = false) async {
        do {
            let entries = try await api.vaultItems().map(VaultEntry.init)
            state = .loaded(entries)
            surfaces.remember(entries, surfaceKey)
        } catch is CancellationError {
            return
        } catch {
            if state.value == nil {
                state = .failed(SettingsFailure(error).message)
            } else if surfacingFailure {
                actionFailure = SettingsFailure(error).message
            }
        }
    }

    func add(_ draft: VaultLoginDraft, api: SettingsAPI) async -> Bool {
        await mutate(api: api) { try await api.addVaultLogin(draft) }
    }

    func add(_ draft: VaultAPIKeyDraft, api: SettingsAPI) async -> Bool {
        await mutate(api: api) { try await api.addVaultAPIKey(draft) }
    }

    func update(_ draft: VaultEditDraft, api: SettingsAPI) async -> Bool {
        await mutate(api: api) { try await api.updateVaultItem(draft) }
    }

    func remove(_ entry: VaultEntry, api: SettingsAPI) async {
        _ = await mutate(api: api) { try await api.removeVaultItem(id: entry.id) }
    }

    private func mutate(api: SettingsAPI, _ operation: () async throws -> Void) async -> Bool {
        isBusy = true
        defer { isBusy = false }
        do {
            try await operation()
            await load(api: api, surfacingFailure: true)
            return true
        } catch {
            actionFailure = SettingsFailure(error).message
            return false
        }
    }
}
