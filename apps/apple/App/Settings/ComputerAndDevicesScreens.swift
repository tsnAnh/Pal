import PalDesign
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
            notice = "Computer reset. It will rebuild the next time a Bot needs it."
        } catch {
            failure = SettingsFailure(error).message
        }
    }
}

struct BotComputerScreen: View {
    let hub: SettingsHub
    let back: () -> Void

    @LazyState private var model: BotComputerSettingsModel
    @State private var confirming = false

    init(hub: SettingsHub, back: @escaping () -> Void) {
        self.hub = hub
        self.back = back
        _model = LazyState { BotComputerSettingsModel(surfaces: hub.connection.surfaces) }
    }

    var body: some View {
        SettingsPage(title: "Bot Computer", identifier: "botComputerScreen", back: back) {
            VStack(alignment: .leading, spacing: PalMetrics.captionToCardGap) {
                GroupedCard(accessibilityIdentifier: "botComputerResetCard") {
                    SettingsRow(
                        title: "Reset Computer",
                        subtitle: "Rebuild from your last saved snapshot. Very recent changes may be lost.",
                        role: .destructive, accessibilityIdentifier: "botComputerResetRow",
                        action: { confirming = true }
                    )
                    .disabled(model.isResetting)
                }
                CardFootnote(model.notice ?? "The one computer your Bots share.", accessibilityIdentifier: "botComputerFootnote")
            }
            GroupedCard(accessibilityIdentifier: "botComputerDiskCard") {
                switch model.state {
                case .loading:
                    SettingsRow.value("Disk space", value: " ", accessibilityIdentifier: "botComputerDisk")
                case .loaded(let summary):
                    SettingsRow.value("Disk space", value: summary.disk.text, accessibilityIdentifier: "botComputerDisk")
                case .failed(let message):
                    SettingsRow.value("Disk space", value: "Unavailable", subtitle: message, accessibilityIdentifier: "botComputerDisk")
                }
            }
        }
        .task { await model.load(api: hub.api) }
        .macConfirm(isPresented: $confirming) {
            MacDialogContent(
                String(localized: "Reset Computer?"),
                message: String(localized: "Rebuild from your last saved snapshot. Very recent changes may be lost."),
                actions: [
                    MacDialogAction("Reset Computer", role: .destructive) { Task { await model.reset(api: hub.api) } },
                    MacDialogAction("Cancel", role: .cancel),
                ]
            )
        }
        .macAlert(isPresented: Binding(get: { model.failure != nil }, set: { if !$0 { model.failure = nil } })) {
            MacDialogContent(
                String(localized: "Bot Computer"),
                message: model.failure ?? "",
                actions: [MacDialogAction("OK", role: .cancel)]
            )
        }
    }
}
