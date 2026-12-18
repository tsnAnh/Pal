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

    var body: some View {
        SheetChrome(accessibilityIdentifier: "settingsSheet", onLeading: onClose) {
            ScrollView {
                VStack(spacing: PalMetrics.cardGap) {
                    accountCard
                    connectAppsCard
                    botCard
                    preferencesCard
                    feedbackCard
                    signOutCard
                    BrandMarkFooter(name: "Pal", version: AppVersion.display, avatar: hub.roster.primaryBot?.spec)
                        .padding(.top, 8)
                        .padding(.bottom, 24)
                }
                .padding(.top, PalMetrics.screenMargin)
            }
            .scrollIndicators(.hidden)
            .accessibilityIdentifier("settingsScroll")
        }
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

    private var accountCard: some View {
        GroupedCard(accessibilityIdentifier: "settingsAccountCard") {
            LeadingSettingsRow(
                title: connection.userName.isEmpty ? "Account" : connection.userName,
                subtitle: connection.gatewayHost,
                trailing: .chevron,
                accessibilityIdentifier: "settingsAccountRow",
                action: { open(.account) }
            ) {
                InitialAvatar(initial: hub.owner.initial(fallback: connection.userInitial), photo: hub.owner.photo)
            }
            .frame(minHeight: 70)
            SettingsRow.navigate(
                "Usage", value: hub.usageHeadline, accessibilityIdentifier: "settingsUsageRow", action: { open(.usage) }
            )
            SettingsRow.navigate(
                "Vault", subtitle: SettingsCopy.vaultSubtitle, accessibilityIdentifier: "settingsVaultRow", action: { open(.vault) }
            )
        }
    }

    private var connectAppsCard: some View {
        GroupedCard(accessibilityIdentifier: "settingsConnectAppsCard") {
            SettingsRow.navigate(
                "Connect apps", subtitle: "Search plugins", accessibilityIdentifier: "settingsConnectAppsRow", action: openConnectApps
            )
        }
    }

    private var botCard: some View {
        VStack(alignment: .leading, spacing: PalMetrics.captionToCardGap) {
            SectionCaption("Bot", accessibilityIdentifier: "settingsBotCaption")
            GroupedCard(accessibilityIdentifier: "settingsBotCard") {
                SettingsRow.toggle(
                    SettingsCopy.timeZoneAutoTitle, subtitle: SettingsCopy.timeZoneAutoSubtitle,
                    isOn: Binding(
                        get: { hub.timeZoneIsAutomatic },
                        set: { enabled in Task { await hub.setTimeZoneAutomatic(enabled) } }
                    ),
                    accessibilityIdentifier: "settingsTimeZoneAutoToggle"
                )
                timeZoneRow
                SettingsRow.navigate("Bot Computer", accessibilityIdentifier: "settingsBotComputerRow", action: { open(.botComputer) })
                SettingsRow.navigate("Model providers", accessibilityIdentifier: "settingsModelProvidersRow", action: { open(.modelProviders) })
                SettingsRow.navigate(
                    GitHubTokenCopy.title, subtitle: GitHubTokenCopy.rowSubtitle,
                    accessibilityIdentifier: "settingsGitHubTokenRow", action: { open(.githubToken) }
                )
                SettingsRow.navigate(
                    ClaudeLoginCopy.title, subtitle: ClaudeLoginCopy.rowSubtitle,
                    accessibilityIdentifier: "settingsClaudeLoginRow", action: { open(.claudeLogin) }
                )
                SettingsRow.navigate(
                    PublicAccessCopy.title, subtitle: PublicAccessCopy.rowSubtitle,
                    accessibilityIdentifier: "settingsPublicAccessRow", action: { open(.publicAccess) }
                )
                SettingsRow.navigate("Bot models", accessibilityIdentifier: "settingsBotModelsRow", action: { open(.botModels) })
                SettingsRow.navigate("Voice and memory", accessibilityIdentifier: "settingsSpeechMemoryRow", action: { open(.speechMemory) })
                SettingsRow.navigate("Server", accessibilityIdentifier: "settingsHermesServiceRow", action: { open(.hermesService) })
                SettingsRow.navigate("Kit", subtitle: HostKitCopy.rowSubtitle, accessibilityIdentifier: "settingsHostKitRow", action: { open(.hostKit) })
                SettingsRow.navigate("Update", accessibilityIdentifier: "settingsHostUpdateRow", action: { open(.hostUpdate) })
                SettingsRow.navigate("Manage your devices", accessibilityIdentifier: "settingsDevicesRow", action: { open(.devices) })
                SettingsRow.navigate("Import Memory", accessibilityIdentifier: "settingsImportMemoryRow", action: { open(.importMemory) })
                if codemode.phase != .hidden {
                    CodemodeRow(model: codemode, api: hub.api)
                }
            }
            CodemodeFailureFootnote(model: codemode)
        }
    }

    @ViewBuilder
    private var timeZoneRow: some View {
        if hub.timeZoneIsAutomatic {
            SettingsRow.value("Time Zone", value: TimeZoneNames.display(hub.timeZoneDisplay), accessibilityIdentifier: "settingsTimeZoneRow")
        } else {
            SettingsRow.navigate(
                "Time Zone", value: TimeZoneNames.display(hub.timeZoneDisplay),
                accessibilityIdentifier: "settingsTimeZoneRow", action: { open(.timeZone) }
            )
        }
    }

    private var preferencesCard: some View {
        GroupedCard(accessibilityIdentifier: "settingsPreferencesCard") {
            SettingsRow.toggle(
                "Notifications",
                isOn: Binding(
                    get: { notifications.isOn },
                    set: { enabled in Task { await notifications.set(enabled, hub: hub, openSettings: openSystemSettings) } }
                ),
                accessibilityIdentifier: "settingsNotificationsToggle"
            )
            if notifications.isOn {
                SettingsRow.navigate(
                    "Notifications by Bot", subtitle: "Choose which Bots can notify you",
                    accessibilityIdentifier: "settingsBotNotificationsRow", action: { open(.botNotifications) }
                )
            }
            SettingsRow.navigate(
                "Appearance", value: appearance.mode.title, accessibilityIdentifier: "settingsAppearanceRow", action: { open(.appearance) }
            )
            SettingsRow.navigate(
                "Language", value: LanguageName.current, accessibilityIdentifier: "settingsLanguageRow", action: openSystemSettings
            )
            SettingsRow.navigate(
                "Haptics", value: hapticsEnabled ? "On" : "Off", accessibilityIdentifier: "settingsHapticsRow", action: { open(.haptics) }
            )
            SettingsRow.navigate("Data sharing", accessibilityIdentifier: "settingsDataSharingRow", action: { open(.dataSharing) })
        }
    }

    private var feedbackCard: some View {
        GroupedCard(accessibilityIdentifier: "settingsFeedbackCard") {
            SettingsRow.navigate("Send Feedback", accessibilityIdentifier: "settingsFeedbackRow", action: { sharingFeedback = true })
            SettingsRow.navigate(
                DiagnosticsCopy.title, subtitle: DiagnosticsCopy.rowSubtitle, accessibilityIdentifier: "settingsDiagnosticsRow",
                action: { open(.diagnostics) }
            )
        }
    }

    private var signOutCard: some View {
        GroupedCard(accessibilityIdentifier: "settingsSignOutCard") {
            SettingsRow.destructive("Sign Out", accessibilityIdentifier: "settingsSignOutRow", action: { confirmingSignOut = true })
        }
    }

    private func openSystemSettings() {
        if let url = SystemSettings.notificationSettingsURL { openURL(url) }
    }
}
