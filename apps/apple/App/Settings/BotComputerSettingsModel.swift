import PalProtocol
import PalSettings
import Observation
import SwiftUI

@MainActor
@Observable
final class BotComputerSettingsModel {
    private(set) var state: Loadable<ComputerSummary> = .loading
    private(set) var isResetting = false
    private(set) var notice: String?
    var failure: String?

    private let surfaces: SurfaceCache
    private static let surfaceKey = SurfaceKey.screen("bot-computer-disk")

    init(surfaces: SurfaceCache) {
        self.surfaces = surfaces
        if let held = surfaces.remembered(ComputerSummary.self, Self.surfaceKey) { state = .loaded(held) }
    }

    func load(api: SettingsAPI) async {
        do {
            let summary = ComputerSummary(try await api.displayStatus())
            state = .loaded(summary)
            surfaces.remember(summary, Self.surfaceKey)
        } catch is CancellationError {
            return
        } catch {
            if state.value == nil { state = .failed(SettingsFailure(error).message) }
        }
    }

    func reset(api: SettingsAPI) async {
        isResetting = true
        notice = nil
        defer { isResetting = false }
        do {
            let summary = ComputerSummary(try await api.resetDisplay())
            state = .loaded(summary)
            surfaces.remember(summary, Self.surfaceKey)
            notice = String(localized: "Computer reset. It will rebuild the next time a Bot needs it.")
        } catch {
            failure = SettingsFailure(error).message
        }
    }
}
