#if os(macOS)
import PalDesign
import SwiftUI

struct MacTimeZoneGroup: View {
    let hub: SettingsHub

    var body: some View {
        MacGroup(title: "Bot") {
            MacCard(identifier: "settingsBotCard") {
                TimeZoneClockSummary(identifier: hub.timeZoneDisplay, style: .row)
                    .padding(.horizontal, SettingsSurface.rowInset)
                    .padding(.vertical, SettingsSurface.rowVerticalPadding)
                divider
                MacRow(
                    title: SettingsCopy.timeZoneAutoTitle, subtitle: SettingsCopy.timeZoneAutoSubtitle,
                    identifier: "settingsTimeZoneAutoRow"
                ) {
                    Toggle(SettingsCopy.timeZoneAutoTitle, isOn: hub.timeZoneAutomaticBinding)
                        .labelsHidden()
                        .palSwitch()
                        .accessibilityIdentifier("settingsTimeZoneAutoToggle")
                }
                divider
                MacRow(title: String(localized: "Time Zone"), identifier: "settingsTimeZoneRow") {
                    if hub.timeZoneIsAutomatic {
                        Text(TimeZoneNames.display(hub.timeZoneDisplay))
                            .font(.subheadline)
                            .foregroundStyle(PalTokens.textSecondary)
                    } else {
                        MacMenuValue(
                            current: TimeZoneNames.display(hub.timeZoneDisplay), selection: hub.timeZoneBinding, identifier: "macTimeZoneMenu"
                        ) {
                            ForEach(TimeZoneCatalog.identifiers, id: \.self) { Text(TimeZoneNames.display($0)).tag($0) }
                        }
                    }
                }
            }
        }
    }

    private var divider: some View {
        PalHairline(color: PalTokens.divider).padding(.horizontal, SettingsSurface.rowInset)
    }
}

#endif
