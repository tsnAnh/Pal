import PalBotProfile
import PalDesign
import PalSettings
import SwiftUI

enum SettingsCopy {
    static let vaultSubtitle = "Logins, cards and contact info your Bots can use"
    static let timeZoneAutoTitle = "Set Time Zone Automatically"
    static let timeZoneAutoSubtitle = "Your Bot's computer follows this device's time zone."
}

struct SettingsSheet: View {
    @Bindable var model: ConnectionModel
    let hub: SettingsHub
    let openConnectApps: () -> Void
    let onClose: () -> Void

    @State private var path: [SettingsRoute]

    init(model: ConnectionModel, hub: SettingsHub, initialRoute: SettingsRoute?, openConnectApps: @escaping () -> Void, onClose: @escaping () -> Void) {
        self.model = model
        self.hub = hub
        self.openConnectApps = openConnectApps
        self.onClose = onClose
        _path = State(initialValue: initialRoute.map { [$0] } ?? [])
    }

    var body: some View {
        NavigationStack(path: $path) {
            SettingsRootView(hub: hub, connection: model, openConnectApps: openConnectApps, onClose: onClose) { path.append($0) }
                .environment(\.sheetChromeHostedInNavigation, true)
                .navigationDestination(for: SettingsRoute.self) { route in
                    SettingsDestination(route: route, hub: hub, connection: model, open: { path.append($0) }, back: { path.removeLast() })
                        .environment(\.sheetChromeHostedInNavigation, true)
                }
        }
        .environment(\.groupedCardDividers, true)
        .environment(\.groupedCardStyle, .insetGrouped)
        .macAlert(isPresented: Binding(get: { hub.message != nil }, set: { if !$0 { hub.message = nil } })) {
            MacDialogContent(
                String(localized: "Settings"),
                message: hub.message ?? "",
                actions: [MacDialogAction("OK", role: .cancel)]
            )
        }
        .task { await hub.refresh() }
    }
}

private struct SettingsDestination: View {
    let route: SettingsRoute
    let hub: SettingsHub
    let connection: ConnectionModel
    let open: (SettingsRoute) -> Void
    let back: () -> Void

    var body: some View {
        switch route {
        case .account: AccountScreen(hub: hub, connection: connection, open: open, back: back)
        case .changePassword: ChangePasswordScreen(hub: hub, connection: connection, back: back)
        case .usage: UsageScreen(hub: hub, back: back)
        case .vault: VaultScreen(hub: hub, back: back)
        case .timeZone: TimeZoneScreen(hub: hub, back: back)
        case .botComputer: BotComputerScreen(hub: hub, back: back)
        case .devices: DevicesScreen(hub: hub, connection: connection, back: back)
        case .hermesService: PalServiceScreen(hub: hub, back: back)
        case .hostUpdate: HostUpdateScreen(hub: hub, back: back)
        case .modelProviders: ModelProvidersScreen(hub: hub, back: back)
        case .githubToken: GitHubTokenScreen(hub: hub, back: back)
        case .claudeLogin: ClaudeLoginScreen(hub: hub, back: back)
        case .hostKit: HostKitScreen(hub: hub, back: back)
        case .publicAccess: PublicAccessScreen(hub: hub, back: back)
        case .botModels: BotModelsScreen(hub: hub, back: back)
        case .speechMemory: SpeechMemoryScreen(hub: hub, back: back)
        case .importMemory: ImportMemoryScreen(hub: hub, back: back)
        case .botNotifications: BotNotificationsScreen(hub: hub, back: back)
        case .appearance: AppearanceScreen(back: back)
        case .haptics: HapticsScreen(back: back)
        case .dataSharing: DataSharingScreen(hub: hub, back: back)
        case .diagnostics: DiagnosticsScreen(back: back)
        }
    }
}

struct SettingsRootView: View {
    let hub: SettingsHub
    let connection: ConnectionModel
    let openConnectApps: () -> Void
    let onClose: () -> Void
    let open: (SettingsRoute) -> Void

    @Environment(AppearanceStore.self) private var appearance
    @Environment(\.openURL) private var openURL
    @AppStorage(SettingsDefaults.hapticsKey) private var hapticsEnabled = true
    @State private var notifications = SystemNotifications()
    @State private var confirmingSignOut = false
    @State private var sharingFeedback = false
    @State private var codemode = CodemodeModel()
    @State private var query = ""

    private var visibleGroups: [SettingsGroup] {
        groups.compactMap { $0.filtered(by: query) }
    }

    var body: some View {
        SheetChrome(title: String(localized: "Settings"), leading: .done, accessibilityIdentifier: "settingsSheet", onLeading: onClose) {
            ScrollView {
                VStack(spacing: PalMetrics.cardGap) { // perf-lint: ok
                    ForEach(visibleGroups) { group in
                        SettingsGroupView(group: group)
                    }
                    if query.isEmpty {
                        signOutCard
                        BrandMarkFooter(name: "Pal", version: AppVersion.display, avatar: hub.roster.primaryBot?.spec)
                            .padding(.top, 8)
                            .padding(.bottom, 24)
                    } else if visibleGroups.isEmpty {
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
        .task { await notifications.refresh() }
        .task { await codemode.load(api: hub.api) }
        .shareSheet(isPresented: $sharingFeedback) { [FeedbackReport.text(connection: connection)] }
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

    private var groups: [SettingsGroup] {
        [accountGroup, botsGroup, serverGroup, appGroup]
    }

    private var accountGroup: SettingsGroup {
        let title = connection.userName.isEmpty ? String(localized: "Account") : connection.userName
        return SettingsGroup(id: "settingsAccountCard", caption: String(localized: "Account"), entries: [
            SettingsEntry(title, keywords: [String(localized: "Account"), String(localized: "Password"), String(localized: "Photo")]) {
                LeadingSettingsRow(
                    title: title,
                    subtitle: connection.gatewayHost,
                    trailing: .chevron,
                    leadingSpacing: 12,
                    accessibilityIdentifier: "settingsAccountRow",
                    action: { open(.account) },
                    leading: { InitialAvatar(initial: hub.owner.initial(fallback: connection.userInitial), photo: hub.owner.photo) }
                )
                .frame(minHeight: 64)
            },
        ])
    }

    private var botsGroup: SettingsGroup {
        SettingsGroup(id: "settingsBotCard", caption: String(localized: "Bots"), entries: [
            navigate("Providers", icon: "cube", id: "settingsModelProvidersRow") { open(.modelProviders) },
            navigate("Usage", icon: "chart.bar", value: hub.usageHeadline, id: "settingsUsageRow") { open(.usage) },
            navigate("Bot models", icon: "cpu", id: "settingsBotModelsRow") { open(.botModels) },
            navigate("Voice and memory", icon: "waveform", id: "settingsSpeechMemoryRow") { open(.speechMemory) },
            navigate(ClaudeLoginCopy.title, icon: "key", subtitle: ClaudeLoginCopy.rowSubtitle, id: "settingsClaudeLoginRow") {
                open(.claudeLogin)
            },
            navigate(
                GitHubTokenCopy.title, icon: "chevron.left.forwardslash.chevron.right", subtitle: GitHubTokenCopy.rowSubtitle,
                id: "settingsGitHubTokenRow"
            ) { open(.githubToken) },
            navigate("Connect apps", icon: "square.grid.2x2", subtitle: "Search plugins", id: "settingsConnectAppsRow", action: openConnectApps),
            navigate("Import Memory", icon: "square.and.arrow.down", id: "settingsImportMemoryRow") { open(.importMemory) },
        ])
    }

    private var serverGroup: SettingsGroup {
        var entries = [
            navigate("Computer", icon: "desktopcomputer", id: "settingsBotComputerRow") { open(.botComputer) },
            navigate("Vault", icon: "lock", subtitle: SettingsCopy.vaultSubtitle, id: "settingsVaultRow") { open(.vault) },
            navigate("Server", icon: "server.rack", id: "settingsHermesServiceRow") { open(.hermesService) },
            navigate(PublicAccessCopy.title, icon: "globe", subtitle: PublicAccessCopy.rowSubtitle, id: "settingsPublicAccessRow") {
                open(.publicAccess)
            },
            navigate("Kit", icon: "shippingbox", subtitle: HostKitCopy.rowSubtitle, id: "settingsHostKitRow") { open(.hostKit) },
            navigate("Update", icon: "arrow.down.circle", id: "settingsHostUpdateRow") { open(.hostUpdate) },
            navigate("Manage your devices", icon: "iphone", id: "settingsDevicesRow") { open(.devices) },
            toggle(
                SettingsCopy.timeZoneAutoTitle, icon: "clock", subtitle: SettingsCopy.timeZoneAutoSubtitle, id: "settingsTimeZoneAutoToggle",
                isOn: Binding(get: { hub.timeZoneIsAutomatic }, set: { enabled in Task { await hub.setTimeZoneAutomatic(enabled) } })
            ),
            timeZoneEntry,
        ]
        if codemode.phase != .hidden {
            entries.append(SettingsEntry("Codemode") { CodemodeRow(model: codemode, api: hub.api) })
        }
        return SettingsGroup(
            id: "settingsServerCard", caption: String(localized: "Your server"), entries: entries,
            footer: AnyView(CodemodeFailureFootnote(model: codemode))
        )
    }

    private var timeZoneEntry: SettingsEntry {
        let value = TimeZoneNames.display(hub.timeZoneDisplay)
        if hub.timeZoneIsAutomatic {
            return SettingsEntry("Time Zone") {
                SettingsRow.value("Time Zone", value: value, icon: .symbol("globe.americas"), accessibilityIdentifier: "settingsTimeZoneRow")
            }
        }
        return navigate("Time Zone", icon: "globe.americas", value: value, id: "settingsTimeZoneRow") { open(.timeZone) }
    }

    private var appGroup: SettingsGroup {
        var entries = [
            toggle(
                "Notifications", icon: "bell", id: "settingsNotificationsToggle",
                isOn: Binding(
                    get: { notifications.isOn },
                    set: { enabled in Task { await notifications.set(enabled, hub: hub, openSettings: openSystemSettings) } }
                )
            ),
        ]
        if notifications.isOn {
            entries.append(
                navigate("Notifications by Bot", icon: "bell.badge", subtitle: "Choose which Bots can notify you", id: "settingsBotNotificationsRow") {
                    open(.botNotifications)
                }
            )
        }
        entries += [
            navigate("Appearance", icon: "circle.lefthalf.filled", value: appearance.mode.title, id: "settingsAppearanceRow") { open(.appearance) },
            navigate("Language", icon: "character.bubble", value: LanguageName.current, id: "settingsLanguageRow", action: openSystemSettings),
            navigate("Haptics", icon: "hand.tap", value: hapticsEnabled ? "On" : "Off", id: "settingsHapticsRow") { open(.haptics) },
            navigate("Data sharing", icon: "hand.raised", id: "settingsDataSharingRow") { open(.dataSharing) },
            navigate("Send Feedback", icon: "envelope", id: "settingsFeedbackRow") { sharingFeedback = true },
            navigate(DiagnosticsCopy.title, icon: "stethoscope", subtitle: DiagnosticsCopy.rowSubtitle, id: "settingsDiagnosticsRow") {
                open(.diagnostics)
            },
        ]
        return SettingsGroup(id: "settingsPreferencesCard", caption: String(localized: "App"), entries: entries)
    }

    private var signOutCard: some View {
        GroupedCard(accessibilityIdentifier: "settingsSignOutCard") {
            SettingsRow.destructive("Sign Out", accessibilityIdentifier: "settingsSignOutRow", action: { confirmingSignOut = true })
        }
    }

    private func navigate(
        _ title: String, icon: String, subtitle: String? = nil, value: String? = nil, id: String, action: @escaping () -> Void
    ) -> SettingsEntry {
        SettingsEntry(title, keywords: subtitle.map { [$0] } ?? []) {
            SettingsRow.navigate(title, subtitle: subtitle, value: value, icon: .symbol(icon), accessibilityIdentifier: id, action: action)
        }
    }

    private func toggle(_ title: String, icon: String, subtitle: String? = nil, id: String, isOn: Binding<Bool>) -> SettingsEntry {
        SettingsEntry(title, keywords: subtitle.map { [$0] } ?? []) {
            SettingsRow(title: title, subtitle: subtitle, trailing: .toggle(isOn), icon: .symbol(icon), accessibilityIdentifier: id)
        }
    }

    private func openSystemSettings() {
        if let url = SystemSettings.notificationSettingsURL { openURL(url) }
    }
}

struct SettingsEntry: Identifiable {
    let title: String
    let keywords: [String]
    let row: AnyView

    var id: String { title }

    init<Row: View>(_ title: String, keywords: [String] = [], @ViewBuilder row: () -> Row) {
        self.title = title
        self.keywords = keywords
        self.row = AnyView(row())
    }

    func matches(_ query: String) -> Bool {
        ([title] + keywords).contains { $0.localizedStandardContains(query) }
    }
}

struct SettingsGroup: Identifiable {
    let id: String
    let caption: String
    let entries: [SettingsEntry]
    var footer: AnyView?

    func filtered(by query: String) -> SettingsGroup? {
        let needle = query.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !needle.isEmpty else { return self }
        if caption.localizedStandardContains(needle) { return self }
        let kept = entries.filter { $0.matches(needle) }
        return kept.isEmpty ? nil : SettingsGroup(id: id, caption: caption, entries: kept)
    }
}

private struct SettingsGroupView: View {
    let group: SettingsGroup

    var body: some View {
        VStack(alignment: .leading, spacing: PalMetrics.captionToCardGap) {
            SectionCaption(group.caption, accessibilityIdentifier: "\(group.id)-caption")
            GroupedCard(accessibilityIdentifier: group.id) {
                ForEach(group.entries) { $0.row }
            }
            if let footer = group.footer { footer }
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
