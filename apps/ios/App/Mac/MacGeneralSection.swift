#if os(macOS)
import PalBotProfile
import PalDesign
import PalSettings
import SwiftUI

struct MacGeneralSection: View {
    let hub: SettingsHub
    let connection: ConnectionModel

    @Environment(AppearanceStore.self) private var appearance
    @Environment(\.openURL) private var openURL
    @State private var notifications = SystemNotifications()
    @LazyState private var sharing: DataSharingModel
    @State private var confirmingSignOut = false
    @State private var confirmingAdd = false

    init(hub: SettingsHub, connection: ConnectionModel) {
        self.hub = hub
        self.connection = connection
        _sharing = LazyState { DataSharingModel(surfaces: connection.surfaces) }
    }

    private static let themes: [AppearanceMode] = [.followSystem, .light, .dark, .black]
    private static let zones = TimeZone.knownTimeZoneIdentifiers.sorted()
    private static let languageSettingsURL = URL(string: "x-apple.systempreferences:com.apple.Localization-Settings.extension")

    private var themeSelection: Binding<AppearanceMode> {
        Binding(
            get: { appearance.mode },
            set: { appearance.mode = $0 }
        )
    }

    private var zoneSelection: Binding<String> {
        Binding(
            get: { hub.timeZoneDisplay }, set: { identifier in Task { await hub.setTimeZone(identifier) } }
        )
    }

    private var accountName: String { connection.userName.isEmpty ? String(localized: "Account") : connection.userName }

    var body: some View {
        MacSectionPage(section: .general) {
            accountCard
            MacAboutYouCard(hub: hub)
            appearanceCard
            systemCard
            botCard
            privacyCard
        }
        .task { await notifications.refresh() }
        .task { await sharing.load(api: hub.api) }
        .macConfirm(isPresented: $confirmingSignOut) {
            MacDialogContent(String(localized: "Sign out of Pal on this device?"), actions: [
                MacDialogAction("Sign Out", role: .destructive) { Task { await connection.signOut() } },
                MacDialogAction("Cancel", role: .cancel)
            ])
        }
        .macConfirm(isPresented: $confirmingAdd) {
            MacDialogContent(String(localized: "Signing in with another account replaces this one on this device."), actions: [
                MacDialogAction("Continue", role: .destructive) { Task { await connection.signOut() } },
                MacDialogAction("Cancel", role: .cancel)
            ])
        }
        .macAlert(isPresented: Binding(get: { hub.message != nil }, set: { if !$0 { hub.message = nil } })) {
            MacDialogContent(String(localized: "Settings"), message: hub.message ?? "", actions: [
                MacDialogAction("OK", role: .cancel)
            ])
        }
    }

    private var accountCard: some View {
        MacGroup(title: "Account") {
            MacCard(identifier: "settingsAccountCard") {
                HStack(spacing: 12) {
                    InitialAvatar(initial: hub.owner.initial(fallback: connection.userInitial), diameter: 40, photo: hub.owner.photo)
                    HStack(spacing: 6) {
                        Text(accountName)
                            .font(.system(size: 12, weight: .medium))
                            .foregroundStyle(PalTokens.textPrimary)
                            .accessibilityElement(children: .ignore)
                            .accessibilityLabel(Text(verbatim: accountName))
                            .accessibilityIdentifier("settingsAccountRow")
                        if !connection.userName.isEmpty {
                            Button {
                                NSPasteboard.general.clearContents()
                                NSPasteboard.general.setString(connection.userName, forType: .string)
                            } label: {
                                PalIcon("doc.on.doc", ink: .secondary)
                                    .font(.system(size: 10))
                                    .frame(width: 18, height: 18)
                                    .contentShape(Rectangle())
                            }
                            .buttonStyle(.plain)
                            .help(String(localized: "Copy"))
                            .accessibilityLabel(Text("Copy account name"))
                            .accessibilityIdentifier("settingsAccountCopy")
                        }
                    }
                    Spacer()
                    PalGlassContainer(spacing: 6) {
                        HStack(spacing: 6) {
                            Button("Add account") { confirmingAdd = true }
                                .glassButtonStyle()
                                .accessibilityIdentifier("accountAddRow")
                            Button("Sign Out") { confirmingSignOut = true }
                                .glassButtonStyle()
                                .accessibilityIdentifier("settingsSignOutRow")
                        }
                    }
                }
                .padding(.horizontal, 15)
                .padding(.vertical, 14)
            }
        }
    }

    private var appearanceCard: some View {
        MacGroup(title: "Appearance") {
            MacCard(identifier: "settingsAppearanceCard") {
                MacRow(title: String(localized: "Theme"), identifier: "settingsAppearanceRow") {
                    MacMenuValue(current: themeSelection.wrappedValue.title, selection: themeSelection, identifier: "macThemeMenu") {
                        ForEach(Self.themes) { mode in Text(mode.title).tag(mode) }
                    }
                }
                Button {
                    if let url = Self.languageSettingsURL { openURL(url) }
                } label: {
                    MacRow(title: String(localized: "Language"), identifier: "settingsLanguageRow") {
                        MacValueLabel(text: String(localized: "Follow System"))
                    }
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
            }
        }
    }

    private var systemCard: some View {
        MacGroup(title: "System") {
            MacCard(identifier: "settingsPreferencesCard") {
                MacRow(
                    title: String(localized: "Notifications"),
                    subtitle: String(localized: "Get notified when a Bot finishes"),
                    identifier: "settingsNotificationsRow"
                ) {
                    Toggle("Notifications", isOn: Binding(
                        get: { notifications.isOn },
                        set: { enabled in Task { await notifications.set(enabled, hub: hub, openSettings: openSystemSettings) } }
                    ))
                    .labelsHidden()
                    .palSwitch()
                    .accessibilityIdentifier("settingsNotificationsToggle")
                }
            }
        }
    }

    private var botCard: some View {
        MacGroup(title: "Bot") {
            MacCard(identifier: "settingsBotCard") {
                MacRow(
                    title: SettingsCopy.timeZoneAutoTitle, subtitle: SettingsCopy.timeZoneAutoSubtitle,
                    identifier: "settingsTimeZoneAutoRow"
                ) {
                    Toggle(SettingsCopy.timeZoneAutoTitle, isOn: Binding(
                        get: { hub.timeZoneIsAutomatic },
                        set: { enabled in Task { await hub.setTimeZoneAutomatic(enabled) } }
                    ))
                    .labelsHidden()
                    .palSwitch()
                    .accessibilityIdentifier("settingsTimeZoneAutoToggle")
                }
                MacRow(title: String(localized: "Time Zone"), identifier: "settingsTimeZoneRow") {
                    if hub.timeZoneIsAutomatic {
                        Text(TimeZoneNames.display(hub.timeZoneDisplay))
                            .font(.system(size: 11.5))
                            .foregroundStyle(PalTokens.textSecondary)
                    } else {
                        MacMenuValue(current: TimeZoneNames.display(hub.timeZoneDisplay), selection: zoneSelection, identifier: "macTimeZoneMenu") {
                            ForEach(Self.zones, id: \.self) { Text(TimeZoneNames.display($0)).tag($0) }
                        }
                    }
                }
            }
        }
    }

    @ViewBuilder
    private var privacyCard: some View {
        if case .loaded(let metrics) = sharing.state {
            MacGroup(title: "Data sharing") {
                MacCard(identifier: "dataSharingCard") {
                    MacRow(
                        title: String(localized: "Share usage data"),
                        subtitle: String(localized: "Help improve Pal with anonymous usage information."),
                        identifier: "dataSharingEnabledRow"
                    ) {
                        Toggle("Share usage data", isOn: Binding(
                            get: { metrics.enabled },
                            set: { value in Task { await sharing.set(enabled: value, send: metrics.send, api: hub.api) } }
                        ))
                        .labelsHidden()
                        .palSwitch()
                        .accessibilityIdentifier("dataSharingEnabledToggle")
                    }
                    MacRow(
                        title: String(localized: "Send reports automatically"),
                        subtitle: String(localized: "Upload the shared usage data to Pal."),
                        identifier: "dataSharingSendRow"
                    ) {
                        Toggle("Send reports automatically", isOn: Binding(
                            get: { metrics.enabled && metrics.send },
                            set: { value in Task { await sharing.set(enabled: metrics.enabled, send: value, api: hub.api) } }
                        ))
                        .labelsHidden()
                        .palSwitch()
                        .disabled(!metrics.enabled)
                        .accessibilityIdentifier("dataSharingSendToggle")
                    }
                }
                MacFootnote(text: String(localized: "Your conversations are never part of this data."))
            }
        }
    }

    private func openSystemSettings() {
        if let url = SystemSettings.notificationSettingsURL { openURL(url) }
    }
}

#endif
