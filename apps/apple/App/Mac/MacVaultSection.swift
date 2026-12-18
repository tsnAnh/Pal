#if os(macOS)
import PalBotProfile
import PalDesign
import PalSettings
import SwiftUI

enum MacVaultFilter: String, CaseIterable, Identifiable {
    case all
    case logins
    case apiKeys
    case payments
    case contact

    var id: Self { self }

    var title: String {
        switch self {
        case .all: String(localized: "All")
        case .logins: String(localized: "Logins")
        case .apiKeys: String(localized: "API keys")
        case .payments: String(localized: "Payments")
        case .contact: String(localized: "Contact info")
        }
    }

    func includes(_ entry: VaultEntry) -> Bool {
        switch self {
        case .all: true
        case .logins: entry.kind == .login
        case .apiKeys: entry.kind == .apiKey
        case .payments: entry.kind == .payment
        case .contact: entry.kind == .address
        }
    }
}

struct MacPublicAccessSection: View {
    @LazyState private var model: WebhookRoutesModel
    @State private var adding = false

    init(hub: SettingsHub) {
        _model = LazyState { WebhookRoutesModel.make(hub: hub) }
    }

    var body: some View {
        MacSectionPage(
            section: .publicAccess,
            accessory: {
                if model.canManage {
                    Button("Add address") { adding = true }
                        .glassButtonStyle(prominent: true)
                        .accessibilityIdentifier("publicAccessAddButton")
                }
            },
            content: { PublicAccessContent(model: model, adding: $adding) }
        )
        .task { await model.refresh() }
    }
}

struct MacVaultSection: View {
    let hub: SettingsHub

    @LazyState private var model: VaultModel
    @State private var filter = MacVaultFilter.all
    @State private var query = ""
    @State private var adding = false
    @State private var editing: VaultEntry?
    @State private var removing: VaultEntry?

    init(hub: SettingsHub) {
        self.hub = hub
        _model = LazyState { VaultModel(surfaces: hub.connection.surfaces) }
    }

    var body: some View {
        MacSectionPage(
            section: .vault,
            accessory: {
                Button("New item") { adding = true }
                    .glassButtonStyle(prominent: true)
                    .accessibilityIdentifier("vaultAddButton")
            },
            content: {
                switch model.state {
                case .loading: MacCard { MacLoading() }
                case .failed(let message): MacFailure(message: message) { Task { await model.load(api: hub.api) } }
                case .loaded(let entries): loaded(entries)
                }
            }
        )
        .task { await model.load(api: hub.api) }
        .macSheet(isPresented: $adding, size: .form) {
            AddVaultSheet(model: model, api: hub.api) { adding = false }
        }
        .macSheet(item: $editing, size: .form) { entry in
            VaultEditSheet(model: model, api: hub.api, entry: entry) { editing = nil }
        }
        .macConfirm(isPresented: Binding(get: { removing != nil }, set: { if !$0 { removing = nil } })) {
            MacDialogContent(String(localized: "Remove this item from your vault?"), message: removing?.title ?? "", actions: [
                MacDialogAction("Remove", role: .destructive, identifier: "vaultRemoveConfirm") {
                    if let entry = removing { Task { await model.remove(entry, api: hub.api) } }
                    removing = nil
                },
                MacDialogAction("Cancel", role: .cancel) { removing = nil }
            ])
        }
        .macAlert(isPresented: Binding(get: { model.actionFailure != nil }, set: { if !$0 { model.actionFailure = nil } })) {
            MacDialogContent(String(localized: "Vault"), message: model.actionFailure ?? "", actions: [
                MacDialogAction("OK", role: .cancel)
            ])
        }
    }

    private func visible(_ entries: [VaultEntry]) -> [VaultEntry] {
        let needle = query.trimmingCharacters(in: .whitespacesAndNewlines)
        return entries.filter { entry in
            filter.includes(entry)
                && (needle.isEmpty || entry.title.localizedStandardContains(needle) || (entry.subtitle?.localizedStandardContains(needle) ?? false))
        }
    }

    @ViewBuilder
    private func loaded(_ entries: [VaultEntry]) -> some View {
        HStack(spacing: 4) {
            MacOverflowScroll(.horizontal) { HStack(spacing: 4) { ForEach(MacVaultFilter.allCases) { tab($0, count: entries.filter($0.includes).count) } } }
            .frame(maxWidth: .infinity, alignment: .leading)
            HStack(spacing: 6) {
                PalIcon("magnifyingglass", ink: .secondary).font(.system(size: 11))
                PalTextField("Search Vault",
                             text: $query)
                    .font(.system(size: 12))
                    .accessibilityIdentifier("vaultSearchField")
            }
            .padding(.horizontal, 12)
            .frame(width: 165, height: 28)
            .palGlass(Capsule(), interactive: false)
        }
        .padding(.top, 6)
        let shown = visible(entries)
        VStack(alignment: .leading, spacing: 0) {
            MacCard(identifier: "vaultCard") {
                if shown.isEmpty {
                    MacEmptyRow(text: entries.isEmpty ? "Your vault is empty" : "No matching items", identifier: "vaultEmptyRow")
                } else {
                    ForEach(shown) { row($0) }
                }
            }
            MacFootnote(
                text: String(localized: """
                Passwords and API keys are stored encrypted on the computer that runs Pal. \
                Your Bots can use them but never read them.
                """),
                identifier: "vaultFootnote"
            )
        }
    }

    private func tab(_ item: MacVaultFilter, count: Int) -> some View {
        let selected = filter == item
        return Button { filter = item } label: {
            HStack(spacing: 4) {
                Text(item.title)
                Text("\(count)").foregroundStyle(PalTokens.textTertiary)
            }
            .font(.system(size: 12))
            .foregroundStyle(selected ? PalTokens.textPrimary : PalTokens.textSecondary)
            .padding(.horizontal, 9)
            .frame(height: 24)
            .background(selected ? PalTokens.selected : .clear, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(Text("\(item.title) \(count)"))
        .accessibilityAddTraits(selected ? .isSelected : [])
        .accessibilityIdentifier("macVaultTab-\(item.rawValue)")
    }

    private func row(_ entry: VaultEntry) -> some View {
        HStack(spacing: 10) {
            PalIcon(entry.kind.symbolName, ink: .secondary)
                .font(.system(size: 11))
                .frame(width: 24, height: 24)
                .background(PalTokens.control, in: RoundedRectangle(cornerRadius: 6, style: .continuous))
            VStack(alignment: .leading, spacing: 1) {
                Text(entry.title).font(.system(size: 12, weight: .medium)).foregroundStyle(PalTokens.textPrimary).lineLimit(1)
                if let subtitle = entry.subtitle {
                    Text(subtitle).font(.system(size: 11)).foregroundStyle(PalTokens.textSecondary).lineLimit(1)
                }
            }
            Spacer()
            if entry.isEditable {
                Button("Edit") { editing = entry }
                    .glassButtonStyle()
                    .accessibilityIdentifier("vaultEditButton-\(entry.id)")
            }
            if entry.isRemovable {
                Button("Remove") { removing = entry }
                    .glassButtonStyle()
                    .accessibilityIdentifier("vaultRemove-\(entry.id)")
            }
        }
        .padding(.horizontal, 13)
        .frame(minHeight: 46)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("vaultItem-\(entry.id)")
    }
}

#endif
