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

    var body: some View {
        MacSectionPage(section: .general) {
            MacAccountCard(hub: hub, connection: connection)
            MacAboutYouCard(hub: hub)
            appearanceCard
            systemCard
            botCard
            privacyCard
        }
        .task { await notifications.refresh() }
        .task { await sharing.load(api: hub.api) }
        .macAlert(isPresented: Binding(get: { hub.message != nil }, set: { if !$0 { hub.message = nil } })) {
            MacDialogContent(String(localized: "Settings"), message: hub.message ?? "", actions: [
                MacDialogAction("OK", role: .cancel)
            ])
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
