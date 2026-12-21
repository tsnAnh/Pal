import PalBotProfile
import PalDesign
import PalSettings
import SwiftUI

struct SettingsRootView: View {
    let hub: SettingsHub
    let connection: ConnectionModel
    let onClose: () -> Void
    let open: (SettingsDestination) -> Void

    @Environment(AppearanceStore.self) private var appearance
    @State private var confirmingSignOut = false
    @State private var query = ""

    private var searching: Bool { !SettingsSearch.needle(query).isEmpty }

    private var accountTitle: String { connection.userName.isEmpty ? String(localized: "Account") : connection.userName }

    private var showsAccount: Bool {
        !searching || SettingsDestination.account.matches(query) || SettingsSearch.matches(query, terms: [connection.userName])
    }

    private var groups: [(group: SettingsGroup, entries: [SettingsDestination])] {
        [SettingsGroup.bots, .server, .device, .help].compactMap { group in
            let entries = SettingsDestination.listed(in: group, query: query, platform: .phone, availability: hub.availability)
            return entries.isEmpty ? nil : (group, entries)
        }
    }

    var body: some View {
        SheetChrome(title: String(localized: "Settings"), leading: .done, accessibilityIdentifier: "settingsSheet", onLeading: onClose) {
            ScrollView {
                VStack(spacing: PalMetrics.cardGap) { // perf-lint: ok
                    if showsAccount { accountCard }
                    if !searching { SettingsTilesGrid(hub: hub, open: open) }
                    ForEach(groups, id: \.group) { entry in
                        groupView(entry.group, entry.entries)
                    }
                    if !searching {
                        signOutCard
                        BrandMarkFooter(name: "Pal", version: AppVersion.display, avatar: hub.roster.primaryBot?.spec)
                            .padding(.top, 8)
                            .padding(.bottom, 24)
                    } else if !showsAccount && groups.isEmpty {
                        ContentUnavailableView.search(text: query)
                            .accessibilityIdentifier("settingsSearchEmpty")
                    }
                }
                .padding(.top, 8)
            }
            .scrollIndicators(.hidden)
            .scrollDismissesKeyboard(.interactively)
            .accessibilityIdentifier("settingsScroll")
        }
        .searchable(text: $query, placement: .settingsSearch, prompt: Text("Search settings"))
        .macConfirm(isPresented: $confirmingSignOut) {
            MacDialogContent(
                String(localized: "Sign out of Pal on this device?"),
                actions: [
                    MacDialogAction("Sign Out", role: .destructive) { Task { await connection.signOut() } },
                    MacDialogAction("Cancel", role: .cancel),
                ]
            )
        }
    }

    private var accountCard: some View {
        GroupedCard(accessibilityIdentifier: "settingsAccountCard") {
            LeadingSettingsRow(
                title: accountTitle,
                subtitle: connection.gatewayHost,
                trailing: .chevron,
                leadingSpacing: 12,
                accessibilityIdentifier: "settingsAccountRow",
                action: { open(.account) },
                leading: { InitialAvatar(initial: hub.owner.initial(fallback: connection.userInitial), photo: hub.owner.photo) }
            )
            .frame(minHeight: 64)
        }
    }

    private func groupView(_ group: SettingsGroup, _ entries: [SettingsDestination]) -> some View {
        VStack(alignment: .leading, spacing: PalMetrics.captionToCardGap) {
            SectionCaption(group.title, accessibilityIdentifier: group.captionIdentifier)
            GroupedCard(accessibilityIdentifier: "settings-\(group.rawValue)-card") {
                ForEach(entries) { row($0) }
            }
            if group == .bots { CodemodeFailureFootnote(model: hub.codemode) }
        }
    }

    @ViewBuilder
    private func row(_ destination: SettingsDestination) -> some View {
        switch destination {
        case .notifications:
            SettingsRow(
                title: destination.title, trailing: .toggle(notificationsBinding), accessibilityIdentifier: destination.rowIdentifier
            )
        case .codemode:
            CodemodeRow(model: hub.codemode, api: hub.api)
        default:
            SettingsRow.navigate(
                destination.title, subtitle: subtitle(for: destination), value: value(for: destination),
                accessibilityIdentifier: destination.rowIdentifier
            ) { open(destination) }
        }
    }

    @Environment(\.openURL) private var openURL

    private var notificationsBinding: Binding<Bool> {
        Binding(
            get: { hub.notifications.isOn },
            set: { enabled in
                let openSettings = { if let url = SystemSettings.notificationSettingsURL { openURL(url) } }
                Task { await hub.notifications.set(enabled, hub: hub, openSettings: openSettings) }
            }
        )
    }

    private func subtitle(for destination: SettingsDestination) -> String? {
        guard destination == .hostUpdate, let check = hub.summaries.hostUpdate, check.status == .updateAvailable,
              let behind = check.commitsBehind, behind > 0
        else { return destination.subtitle }
        return behind == 1 ? String(localized: "1 change waiting") : String(localized: "\(behind) changes waiting")
    }

    private func value(for destination: SettingsDestination) -> String? {
        switch destination {
        case .usage: hub.usageHeadline
        case .botModels: hub.summaries.primaryModelText
        case .timeZone: hub.timeZoneIsAutomatic ? String(localized: "Automatic") : TimeZoneNames.display(hub.timeZoneDisplay)
        case .appearance: appearance.mode.title
        case .botComputer: diskText
        case .hostUpdate: updateText
        default: nil
        }
    }

    private var diskText: String? {
        guard case .loaded(let computer) = hub.summaries.computer.state else { return nil }
        switch computer.disk {
        case .normal: return String(localized: "Disk normal")
        case .low: return String(localized: "Disk low")
        case .critical: return String(localized: "Disk almost full")
        case .unknown: return nil
        }
    }

    private var updateText: String? {
        switch hub.summaries.hostUpdate?.status {
        case .updateAvailable: String(localized: "Update available")
        case .upToDate: String(localized: "Up to date")
        case .unknown, nil: nil
        }
    }

    private var signOutCard: some View {
        GroupedCard(accessibilityIdentifier: "settingsSignOutCard") {
            SettingsRow.destructive("Sign Out", accessibilityIdentifier: "settingsSignOutRow", action: { confirmingSignOut = true })
        }
    }
}

private extension SearchFieldPlacement {
    static var settingsSearch: SearchFieldPlacement {
        #if os(iOS)
        .navigationBarDrawer(displayMode: .always)
        #else
        .automatic
        #endif
    }
}
