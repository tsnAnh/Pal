import Observation
import PalDesign
import PalProtocol
import PalSettings
import SwiftUI

@MainActor
@Observable
final class DataSharingModel {
    private(set) var state: Loadable<SettingsWire.SharedMetrics> = .loading
    var failure: String?

    private let surfaces: SurfaceCache
    private static let surfaceKey = SurfaceKey.screen("data-sharing")

    init(surfaces: SurfaceCache) {
        self.surfaces = surfaces
    }

    func load(api: SettingsAPI) async {
        if state.value == nil, let cached = await surfaces.value(SettingsWire.SharedMetrics.self, Self.surfaceKey), state.value == nil {
            state = .loaded(cached)
        }
        do {
            adopt(try await api.sharedMetrics())
        } catch is CancellationError {
            return
        } catch {
            if state.value == nil { state = .failed(SettingsFailure(error).message) }
        }
    }

    private func adopt(_ metrics: SettingsWire.SharedMetrics) {
        state = .loaded(metrics)
        surfaces.persist(metrics, Self.surfaceKey)
    }

    func set(enabled: Bool, send: Bool, api: SettingsAPI) async {
        do {
            adopt(try await api.setSharedMetrics(enabled: enabled, send: send))
        } catch {
            failure = SettingsFailure(error).message
            await load(api: api)
        }
    }
}

struct DataSharingSection: View {
    let hub: SettingsHub

    @LazyState private var model: DataSharingModel

    init(hub: SettingsHub) {
        self.hub = hub
        _model = LazyState { DataSharingModel(surfaces: hub.connection.surfaces) }
    }

    private static let promise = String(localized: "Your conversations are never part of this data.")

    var body: some View {
        content
            .task { await model.load(api: hub.api) }
            .macAlert(isPresented: Binding(get: { model.failure != nil }, set: { if !$0 { model.failure = nil } })) {
                MacDialogContent(String(localized: "Data sharing"), message: model.failure ?? "", actions: [MacDialogAction("OK", role: .cancel)])
            }
    }

    @ViewBuilder
    private var content: some View {
        switch model.state {
        case .loading:
            SettingsCard(identifier: "dataSharingLoading") {
                LoadingRow(title: "Data sharing", identifier: "dataSharingLoadingRow")
            }
        case .failed(let message):
            FailureCard(message: message, identifier: "dataSharingFailure") { Task { await model.load(api: hub.api) } }
        case .loaded(let metrics):
            loaded(metrics)
        }
    }

    private func loaded(_ metrics: SettingsWire.SharedMetrics) -> some View {
        VStack(alignment: .leading, spacing: PalMetrics.captionToCardGap) {
            if !SettingsHeroMetrics.isMac {
                SettingsHeroLayout {
                    SettingsIconTile(symbol: "hand.raised", size: .hero, fill: Color(rgb: 0x5B4FC9), glyph: .white)
                    SettingsHeroHeadline(text: Self.promise, identifier: "dataSharingFootnote")
                }
                .padding(.bottom, 14)
            }
            SettingsCard(identifier: "dataSharingCard") {
                SettingsToggleRow(
                    title: String(localized: "Share usage data"),
                    subtitle: String(localized: "Help improve Pal with anonymous usage information."),
                    isOn: Binding(
                        get: { metrics.enabled },
                        set: { value in Task { await model.set(enabled: value, send: metrics.send, api: hub.api) } }
                    ),
                    identifier: "dataSharingEnabledToggle"
                )
                SettingsToggleRow(
                    title: String(localized: "Send reports automatically"),
                    subtitle: String(localized: "Upload the shared usage data to Pal."),
                    isOn: Binding(
                        get: { metrics.enabled && metrics.send },
                        set: { value in Task { await model.set(enabled: metrics.enabled, send: value, api: hub.api) } }
                    ),
                    identifier: "dataSharingSendToggle"
                )
                .disabled(!metrics.enabled)
                .opacity(metrics.enabled ? 1 : 0.5)
            }
            if SettingsHeroMetrics.isMac {
                SettingsFootnote(Self.promise, identifier: "dataSharingFootnote")
            }
        }
    }
}

struct DataSharingScreen: View {
    let hub: SettingsHub
    let back: () -> Void

    var body: some View {
        SettingsPage(title: "Data sharing", identifier: "dataSharingScreen", back: back) {
            DataSharingSection(hub: hub)
        }
    }
}
