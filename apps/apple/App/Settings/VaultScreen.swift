import PalDesign
import PalSettings
import SwiftUI

extension VaultFilter {
    var title: String {
        switch self {
        case .all: String(localized: "All")
        case .logins: String(localized: "Logins")
        case .apiKeys: String(localized: "API keys")
        case .payments: String(localized: "Payments")
        case .contact: String(localized: "Contact info")
        }
    }
}

struct VaultScreen: View {
    let hub: SettingsHub
    let profile: String?
    let back: () -> Void

    @LazyState private var model: VaultModel
    @State private var filter = VaultFilter.all
    @State private var query = ""
    @State private var adding = false
    @State private var editing: VaultEntry?
    @State private var confirming: VaultEntry?

    init(hub: SettingsHub, profile: String? = nil, back: @escaping () -> Void) {
        self.hub = hub
        self.profile = profile
        self.back = back
        _model = LazyState { VaultModel(surfaces: hub.connection.surfaces, profile: profile) }
    }

    private var api: SettingsAPI { hub.api(for: profile) }

    var body: some View {
        SettingsPage(
            title: SettingsDestination.vault.sidebarTitle, identifier: "vaultScreen", back: back,
            trailing: { addButton },
            content: {
                switch model.state {
                case .loading:
                    SettingsCard(identifier: "vaultLoadingCard") {
                        LoadingRow(title: "Your vault", identifier: "vaultLoadingRow")
                    }
                case .failed(let message):
                    FailureCard(message: message, identifier: "vaultFailure") { Task { await model.load(api: api) } }
                case .loaded(let entries):
                    loaded(entries)
                }
            }
        )
        .task { await model.load(api: api) }
        .macSheet(isPresented: $adding, size: .form) {
            VaultEntrySheet(model: model, api: api, mode: .add) { adding = false }
        }
        .macSheet(item: $editing, size: .form) { entry in
            VaultEntrySheet(model: model, api: api, mode: .edit(entry)) { editing = nil }
        }
        .macConfirm(item: $confirming) { entry in confirmation(for: entry) }
        .macAlert(isPresented: Binding(get: { model.actionFailure != nil }, set: { if !$0 { model.actionFailure = nil } })) {
            MacDialogContent(
                String(localized: "Vault"),
                message: model.actionFailure ?? "",
                actions: [MacDialogAction("OK", role: .cancel)]
            )
        }
    }

    @ViewBuilder
    private var addButton: some View {
        #if os(macOS)
        Button("New item") { adding = true }
            .glassButtonStyle(prominent: true)
            .accessibilityIdentifier("vaultAddButton")
        #else
        Button { adding = true } label: { PalIcon("plus") }
            .accessibilityLabel(Text("Add to vault"))
            .accessibilityIdentifier("vaultAddButton")
        #endif
    }

    @ViewBuilder
    private func loaded(_ entries: [VaultEntry]) -> some View {
        let counts = VaultFilter.counts(in: entries)
        let shown = filter.visible(in: entries, matching: query)
        #if os(macOS)
        SettingsSearchRow(prompt: "Search Vault", text: $query, identifier: "vaultSearchField")
        chips(counts)
        #else
        chips(counts)
        SettingsSearchRow(prompt: "Search Vault", text: $query, identifier: "vaultSearchField")
        #endif
        SettingsRows(identifier: "vaultCard") {
            if shown.isEmpty {
                VaultEmptyState(title: entries.isEmpty ? String(localized: "Your vault is empty") : String(localized: "No matching items"))
            } else {
                ForEach(shown) { entry in
                    VaultEntryRow(entry: entry, open: { confirming = entry }, edit: { editing = entry }, remove: { confirming = entry })
                }
            }
        }
        SettingsFootnote(
            String(localized: "Passwords and API keys are stored encrypted on the computer that runs Pal. Your Bots can use them but never read them."),
            identifier: "vaultFootnote"
        )
    }

    private func chips(_ counts: [VaultFilter: Int]) -> some View {
        FilterChipBar(
            items: VaultFilter.allCases.map { FilterChipItem(id: $0, title: "\($0.title) \(counts[$0] ?? 0)") },
            selection: $filter, accessibilityIdentifier: "vaultFilter", contentMargin: SettingsSurface.chipMargin
        )
    }

    private func confirmation(for entry: VaultEntry) -> MacDialogContent {
        #if os(macOS)
        MacDialogContent(
            String(localized: "Remove this item from your vault?"), message: entry.title,
            actions: [
                MacDialogAction("Remove", role: .destructive, identifier: "vaultRemoveConfirm") { Task { await model.remove(entry, api: api) } },
                MacDialogAction("Cancel", role: .cancel),
            ]
        )
        #else
        MacDialogContent(
            String(localized: "Vault item"), message: entry.title,
            actions: (entry.isEditable ? [MacDialogAction("Edit", identifier: "vaultEditButton-\(entry.id)") { editing = entry }] : [])
                + [
                    MacDialogAction("Remove", role: .destructive, identifier: "vaultRemoveConfirm") { Task { await model.remove(entry, api: api) } },
                    MacDialogAction("Cancel", role: .cancel),
                ]
        )
        #endif
    }
}
