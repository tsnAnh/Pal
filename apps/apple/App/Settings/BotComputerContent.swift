import PalDesign
import PalSettings
import SwiftUI

struct BotComputerScreen: View {
    let hub: SettingsHub
    let back: () -> Void

    var body: some View {
        SettingsPage(title: "Bot Computer", identifier: "botComputerScreen", back: back) {
            BotComputerContent(hub: hub)
        }
    }
}

struct BotComputerContent: View {
    let hub: SettingsHub

    @LazyState private var model: BotComputerSettingsModel
    @State private var confirming = false

    init(hub: SettingsHub) {
        self.hub = hub
        _model = LazyState { BotComputerSettingsModel(surfaces: hub.connection.surfaces) }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: BotComputerMetrics.sectionGap) {
            VStack(alignment: .leading, spacing: PalMetrics.captionToCardGap) {
                #if os(macOS)
                SettingsCaption(String(localized: "Bot's computer"), identifier: "botComputerCaption")
                #endif
                SettingsTwoColumns(
                    first: {
                        ComputerHeroCard(
                            line: model.notice ?? String(localized: "The one computer your Bots share."),
                            isCritical: model.state.value?.disk == .critical
                        )
                    },
                    second: { ComputerDiskCard(state: model.state) }
                )
                .fixedSize(horizontal: false, vertical: true)
            }
            ComputerResetCard(isResetting: model.isResetting) { confirming = true }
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

enum BotComputerMetrics {
    #if os(macOS)
    static let sectionGap: CGFloat = 12
    #else
    static let sectionGap: CGFloat = 22
    #endif
}

extension ComputerSummary.Disk {
    var levelTitle: String {
        switch self {
        case .normal: String(localized: "Normal")
        case .low: String(localized: "Low")
        case .critical: String(localized: "Almost full")
        case .unknown: String(localized: "Unavailable")
        }
    }

    var tone: PalTone {
        switch self {
        case .normal: .good
        case .low: .warning
        case .critical: .bad
        case .unknown: .neutral
        }
    }

    var levelColor: Color {
        switch self {
        case .normal: PalTokens.textPrimary
        case .unknown: PalTokens.textSecondary
        case .low, .critical: tone.softText
        }
    }
}
