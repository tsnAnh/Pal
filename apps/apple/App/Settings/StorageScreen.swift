import PalDesign
import PalProtocol
import PalSettings
import SwiftUI

struct StorageScreen: View {
    let hub: SettingsHub
    let back: () -> Void

    @LazyState private var model: StorageModel
    @State private var selected: String?
    @State private var confirming = false

    private static let surfaceKey = SurfaceKey.screen("storage")

    init(hub: SettingsHub, back: @escaping () -> Void) {
        self.hub = hub
        self.back = back
        _model = LazyState { StorageModel() }
    }

    var body: some View {
        page
            .task { await load() }
            .onChange(of: model.usage) { _, usage in
                if let usage { hub.connection.surfaces.persist(usage, Self.surfaceKey) }
            }
            .macConfirm(isPresented: $confirming) { confirmation }
    }

    private func load() async {
        if model.usage == nil {
            model.restore(await hub.connection.surfaces.value(SettingsWire.StorageUsage.self, Self.surfaceKey))
        }
        await model.load(api: hub.api)
    }

    @ViewBuilder
    private var page: some View {
        #if os(macOS)
        if let selected {
            botScreen(selected)
        } else {
            overview
        }
        #else
        overview
            .navigationDestination(item: $selected) { name in
                botScreen(name).environment(\.sheetChromeHostedInNavigation, true)
            }
        #endif
    }

    private func botScreen(_ name: String) -> some View {
        StorageBotScreen(model: model, hub: hub, name: name) { selected = nil }
    }

    private var overview: some View {
        SettingsPage(title: StorageCopy.title, identifier: "storageScreen", back: back) { content }
            .iOSOnly { $0.sheetBottomAction(keyboardUp: false) { bottomButton } }
            .refreshable { await model.load(api: hub.api) }
    }

    @ViewBuilder
    private var content: some View {
        if let usage = model.usage, usage.measured {
            StorageHero(model: model, usage: usage) { confirming = true }
            StorageBreakdownCard(usage: usage)
            automatic(usage)
            StorageSection(StorageCopy.bots, identifier: "storageBotsCaption") {
                SettingsRowGroup(identifier: "storageBotsCard") {
                    ForEach(usage.bots) { bot in
                        StorageBotRow(bot: bot, row: hub.roster.bots.first { $0.name == bot.profile }) { selected = bot.profile }
                    }
                }
            }
            if !usage.shared.isEmpty {
                StorageSection(StorageCopy.shared, identifier: "storageSharedCaption") {
                    StorageTypesCard(types: usage.shared, identifier: "storageSharedCard")
                }
            }
            if !usage.otherApps.isEmpty {
                StorageSection(StorageCopy.otherApps, identifier: "storageOtherCaption") {
                    StorageTypesCard(types: usage.otherApps, identifier: "storageOtherCard")
                    SettingsFootnote(StorageCopy.otherAppsNote, identifier: "storageOtherFootnote")
                }
            }
        } else if let message = model.loadFailure {
            FailureCard(message: message, identifier: "storageFailure") { Task { await load() } }
        } else {
            StorageSkeleton(isMeasuring: model.usage != nil)
        }
    }

    private func automatic(_ usage: SettingsWire.StorageUsage) -> some View {
        VStack(alignment: .leading, spacing: PalMetrics.captionToCardGap) {
            SettingsCard(identifier: "storageAutomaticCard") {
                SettingsToggleRow(
                    title: StorageCopy.automatic, subtitle: StorageCopy.automaticDetail,
                    isOn: Binding(
                        get: { usage.mode == "enforce" },
                        set: { enabled in Task { await model.setAutomatic(enabled, api: hub.api) } }
                    ),
                    identifier: "storageAutomaticToggle"
                )
                .disabled(model.isSaving)
            }
            if model.saveFailure == .automatic {
                SettingsNoticeLine(notice: .failure(StorageCopy.saveFailed), identifier: "storageSaveFailure")
            } else {
                SettingsFootnote(StorageCopy.kept, identifier: "storageKeptFootnote")
            }
        }
    }

    @ViewBuilder
    private var bottomButton: some View {
        if model.usage?.measured == true {
            SheetBottomButton(
                StorageCopy.cleanTitle(model), isBusy: model.isCleaning, isEnabled: model.canClean,
                accessibilityIdentifier: "storageCleanButton", action: { confirming = true }
            )
        }
    }

    private var confirmation: MacDialogContent {
        MacDialogContent(
            StorageCopy.confirmTitle(model.preview),
            message: StorageCopy.confirmMessage(model.preview),
            actions: [
                MacDialogAction(String(localized: "Cancel"), role: .cancel),
                MacDialogAction(String(localized: "Clean Up"), role: .destructive, identifier: "storageConfirmClean") {
                    Task { await model.clean(api: hub.api) }
                },
            ]
        )
    }
}

extension StorageModel {
    var canClean: Bool { !isCleaning && (preview?.bytes ?? 0) > 0 }
}

enum StorageSize {
    static func text(_ bytes: Int64) -> String {
        bytes.formatted(.byteCount(style: .file, spellsOutZero: false))
    }
}

enum StorageCopy {
    static let title = String(localized: "Storage")
    static let bots = String(localized: "Bots")
    static let shared = String(localized: "Shared by all bots")
    static let otherApps = String(localized: "Other apps on your server")
    static let otherAppsNote = String(localized: "Pal shows these but never deletes them.")
    static let automatic = String(localized: "Clean up automatically")
    static let automaticDetail = String(localized: "When space gets low")
    static let kept = String(localized: "Only removes data your bots can download or make again. Chats, files and sign-ins are always kept.")
    static let saveFailed = String(localized: "Couldn’t save. Check your connection and try again.")
    static let paused = String(localized: "New downloads and builds are paused. Chats still work.")

    @MainActor
    static func cleanTitle(_ model: StorageModel) -> String {
        if model.isCleaning { return String(localized: "Cleaning Up…") }
        guard let bytes = model.preview?.bytes, bytes > 0 else { return String(localized: "Clean Up") }
        return String(localized: "Clean Up \(StorageSize.text(bytes))")
    }

    static func confirmTitle(_ preview: SettingsWire.StorageCleanPreview?) -> String {
        String(localized: "Free up \(StorageSize.text(preview?.bytes ?? 0))?")
    }

    static func confirmMessage(_ preview: SettingsWire.StorageCleanPreview?) -> String {
        var names: [String] = []
        for item in preview?.items ?? [] where !names.contains(item.title) { names.append(item.title) }
        let list = names.formatted(.list(type: .and))
        return String(localized: "This removes: \(list). Chats, files and sign-ins are kept.")
    }

    static func headline(_ level: StorageOverview.Level) -> String {
        switch level {
        case .plenty: String(localized: "Plenty of space")
        case .low: String(localized: "Space is getting low")
        case .full: String(localized: "Almost full")
        case .overBudget: String(localized: "Your bots are out of space")
        }
    }

    @MainActor
    static func detail(_ model: StorageModel, _ usage: SettingsWire.StorageUsage, level: StorageOverview.Level) -> String {
        if model.isCleaning { return String(localized: "You can leave this page. Chats keep working.") }
        if model.cleanFailed { return String(localized: "Couldn’t finish cleaning up. Try again in a moment.") }
        if let freed = model.freedBytes { return String(localized: "Freed \(StorageSize.text(freed)) just now") }
        if level == .full || level == .overBudget { return paused }
        if level == .low { return String(localized: "Clean up soon to keep room for your bots.") }
        if model.preview?.bytes == 0 { return String(localized: "Nothing to clean up right now") }
        return String(localized: "of \(StorageSize.text(usage.totalBytes)) on your server")
    }
}
