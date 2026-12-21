#if os(macOS)
import PalBotProfile
import PalDesign
import PalSettings
import SwiftUI

struct MacGeneralSection: View {
    let hub: SettingsHub
    let connection: ConnectionModel
    let open: (SettingsDestination) -> Void

    init(hub: SettingsHub, connection: ConnectionModel, open: @escaping (SettingsDestination) -> Void) {
        self.hub = hub
        self.connection = connection
        self.open = open
    }

    private static let zones = TimeZone.knownTimeZoneIdentifiers.sorted()

    private var zoneSelection: Binding<String> {
        Binding(
            get: { hub.timeZoneDisplay }, set: { identifier in Task { await hub.setTimeZone(identifier) } }
        )
    }

    var body: some View {
        MacSectionPage(destination: .general) {
            MacAccountSummary(hub: hub, connection: connection)
            SettingsTilesGrid(hub: hub, open: open)
            MacAboutYouCard(hub: hub)
            MacGroup(title: "Appearance") { AppearanceContent() }
            botCard
            MacGroup(title: "Data sharing") { DataSharingSection(hub: hub) }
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
                            .font(.subheadline)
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
}

#endif
