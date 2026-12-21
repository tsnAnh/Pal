import PalDesign
import SwiftUI

struct TimeZoneScreen: View {
    let hub: SettingsHub
    let back: () -> Void

    @State private var query = ""
    @Environment(\.hermesTheme) private var theme

    private var isAutomatic: Bool { hub.timeZoneIsAutomatic }

    var body: some View {
        SettingsPage(title: "Time Zone", identifier: "timeZoneScreen", back: back) {
            VStack(alignment: .leading, spacing: 14) {
                TimeZoneClockSummary(identifier: hub.timeZoneDisplay, style: .hero)
                    .padding(.horizontal, PalMetrics.screenMargin + 6)
                GroupedCard(accessibilityIdentifier: "timeZoneAutoCard") {
                    SettingsRow.toggle(
                        SettingsCopy.timeZoneAutoTitle, subtitle: SettingsCopy.timeZoneAutoSubtitle,
                        isOn: hub.timeZoneAutomaticBinding, accessibilityIdentifier: "settingsTimeZoneAutoToggle"
                    )
                }
                picker
                if isAutomatic {
                    SettingsFootnote(
                        String(localized: "Turn off \(SettingsCopy.timeZoneAutoTitle) to pick a zone."),
                        identifier: "timeZoneAutoFootnote"
                    )
                }
            }
        }
    }

    private var picker: some View {
        let matches = TimeZoneCatalog.matching(query)
        return VStack(alignment: .leading, spacing: 10) {
            searchField
            if matches.isEmpty {
                SettingsFootnote(String(localized: "No time zones match."), identifier: "timeZoneEmpty")
            } else {
                zoneList(matches)
            }
        }
        .disabled(isAutomatic)
        .opacity(isAutomatic ? 0.45 : 1)
    }

    private var searchField: some View {
        HStack(spacing: 8) {
            PalIcon("magnifyingglass", ink: .tertiary)
            PalTextField("Search time zones", text: $query)
                .neverAutocapitalized()
                .autocorrectionDisabled()
                .hermesText(.rowTitle)
        }
        .padding(.horizontal, 14)
        .frame(minHeight: 44)
        .background(Color(theme.palette.groupedCard), in: cardShape)
        .overlay(cardShape.strokeBorder(Color(theme.palette.cardStroke), lineWidth: PalMetrics.separatorThickness))
        .padding(.horizontal, PalMetrics.screenMargin)
        .accessibilityIdentifier("timeZoneSearch")
    }

    private var cardShape: RoundedRectangle {
        RoundedRectangle(cornerRadius: PalMetrics.cardRadius, style: .continuous)
    }

    private func zoneList(_ identifiers: [String]) -> some View {
        LazyVStack(spacing: 0) {
            ForEach(identifiers, id: \.self) { identifier in
                if identifier != identifiers.first {
                    Rectangle()
                        .fill(Color(theme.palette.separator))
                        .frame(height: PalMetrics.separatorThickness)
                        .padding(.horizontal, PalMetrics.rowInset)
                }
                zoneRow(identifier)
            }
        }
        .background(Color(theme.palette.groupedCard), in: cardShape)
        .overlay(cardShape.strokeBorder(Color(theme.palette.cardStroke), lineWidth: PalMetrics.separatorThickness))
        .clipShape(cardShape)
        .padding(.horizontal, PalMetrics.screenMargin)
        .accessibilityIdentifier("timeZoneList")
    }

    private func zoneRow(_ identifier: String) -> some View {
        Button {
            Task {
                await hub.setTimeZone(identifier)
                back()
            }
        } label: {
            HStack(spacing: 12) {
                Text(TimeZoneNames.display(identifier))
                    .hermesText(.rowTitle)
                    .foregroundStyle(Color(theme.palette.textPrimary))
                    .lineLimit(1)
                    .truncationMode(.tail)
                Spacer(minLength: 0)
                if identifier == hub.timeZoneDisplay {
                    PalIcon("checkmark", ink: .primary)
                }
            }
            .padding(.horizontal, PalMetrics.rowInset)
            .frame(maxWidth: .infinity, minHeight: PalMetrics.rowMinimumHeight, alignment: .leading)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityIdentifier("timeZone-\(identifier)")
    }
}
