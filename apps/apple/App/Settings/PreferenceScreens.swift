import PalDesign
import PalProtocol
import PalSettings
import Observation
import SwiftUI

struct TimeZoneScreen: View {
    let hub: SettingsHub
    let back: () -> Void

    @State private var query = ""
    @Environment(\.hermesTheme) private var theme

    private static let identifiers = TimeZone.knownTimeZoneIdentifiers.sorted()

    private var matches: [String] {
        let needle = query.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !needle.isEmpty else { return Self.identifiers }
        return Self.identifiers.filter { TimeZoneNames.display($0).localizedStandardContains(needle) }
    }

    var body: some View {
        SheetChrome(
            title: "Time Zone", leading: .back, accessibilityIdentifier: "timeZoneScreen", onLeading: back
        ) {
            VStack(spacing: 12) {
                GroupedCard(accessibilityIdentifier: "timeZoneAutoCard") {
                    SettingsRow.toggle(
                        SettingsCopy.timeZoneAutoTitle, subtitle: SettingsCopy.timeZoneAutoSubtitle,
                        isOn: Binding(get: { hub.timeZoneIsAutomatic }, set: { enabled in Task { await hub.setTimeZoneAutomatic(enabled) } }),
                        accessibilityIdentifier: "settingsTimeZoneAutoToggle"
                    )
                }
                .padding(.horizontal, PalMetrics.screenMargin)
                if hub.timeZoneIsAutomatic {
                    GroupedCard(accessibilityIdentifier: "timeZoneCurrentCard") {
                        SettingsRow.value(
                            String(localized: "Time Zone"), value: TimeZoneNames.display(hub.timeZoneDisplay),
                            accessibilityIdentifier: "settingsTimeZoneRow"
                        )
                    }
                    .padding(.horizontal, PalMetrics.screenMargin)
                    Spacer(minLength: 0)
                } else {
                    zoneList
                }
            }
        }
    }

    @ViewBuilder
    private var zoneList: some View {
        PalTextField("Search time zones", text: $query)
            .neverAutocapitalized()
            .autocorrectionDisabled()
            .hermesText(.rowTitle)
            .padding(.horizontal, PalMetrics.rowInset)
            .frame(minHeight: PalMetrics.rowMinimumHeight)
            .background(Color(theme.palette.groupedCard), in: RoundedRectangle(cornerRadius: PalMetrics.cardRadius, style: .continuous))
            .padding(.horizontal, PalMetrics.screenMargin)
            .accessibilityIdentifier("timeZoneSearch")
        List(matches, id: \.self) { identifier in
            Button {
                Task {
                    await hub.setTimeZone(identifier)
                    back()
                }
            } label: {
                HStack {
                    Text(TimeZoneNames.display(identifier))
                        .hermesText(.rowTitle)
                        .foregroundStyle(Color(theme.palette.textPrimary))
                    Spacer()
                    if identifier == hub.aboutYou?.timezone {
                        PalIcon("checkmark")
                    }
                }
            }
            .listRowBackground(Color(theme.palette.groupedCard))
            .listRowSeparatorTint(Color(theme.palette.separator))
            .accessibilityIdentifier("timeZone-\(identifier)")
        }
        .scrollContentBackground(.hidden)
        .accessibilityIdentifier("timeZoneList")
    }
}
