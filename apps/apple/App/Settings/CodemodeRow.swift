import PalDesign
import PalProtocol
import PalSettings
import SwiftUI

enum CodemodeCopy {
    static let title = String(localized: "Codemode")
    static let subtitle = String(localized: "Let your bots use connected apps together for one request. Applies to every bot. App approvals still apply.")
    static let blockedSubtitle = String(localized: "Connect an app first. Codemode works across your connected apps.")
    static let failure = String(localized: "Couldn’t change this. Try again.")
    static let saving = String(localized: "Saving")
}

struct CodemodeRow: View {
    let model: CodemodeModel
    let api: SettingsAPI
    var symbol: String?

    var body: some View {
        switch model.phase {
        case .hidden:
            EmptyView()
        case .ready(let status):
            if let symbol { tileToggle(status, symbol: symbol) } else { plainToggle(status) }
        case .saving(let status):
            if let symbol { tileSaving(status, symbol: symbol) } else { plainSaving(status) }
        }
    }

    private func binding(_ status: SettingsWire.Codemode) -> Binding<Bool> {
        Binding(
            get: { status.enabled },
            set: { enabled in Task { await model.set(enabled, api: api) } }
        )
    }

    private func subtitle(_ status: SettingsWire.Codemode) -> String {
        status.available ? CodemodeCopy.subtitle : CodemodeCopy.blockedSubtitle
    }

    private func tileToggle(_ status: SettingsWire.Codemode, symbol: String) -> some View {
        SettingsTileRow(
            title: CodemodeCopy.title, symbol: symbol, subtitle: subtitle(status),
            accessory: .toggle(binding(status)), identifier: "settingsCodemodeToggle"
        )
        .disabled(!status.available && !status.enabled)
    }

    private func tileSaving(_ status: SettingsWire.Codemode, symbol: String) -> some View {
        SettingsTileRow(
            title: CodemodeCopy.title, symbol: symbol, subtitle: CodemodeCopy.subtitle,
            accessory: .spinner, identifier: "settingsCodemodeRow"
        )
        .accessibilityValue(Text(status.enabled ? "On" : "Off"))
    }

    private func plainToggle(_ status: SettingsWire.Codemode) -> some View {
        SettingsRow.toggle(
            CodemodeCopy.title,
            subtitle: subtitle(status),
            isOn: binding(status),
            accessibilityIdentifier: "settingsCodemodeToggle"
        )
        .disabled(!status.available && !status.enabled)
    }

    private func plainSaving(_ status: SettingsWire.Codemode) -> some View {
        SettingsRow(
            title: CodemodeCopy.title,
            subtitle: CodemodeCopy.subtitle,
            valueView: AnyView(
                ProgressView()
                    .accessibilityLabel(Text(CodemodeCopy.saving))
                    .accessibilityIdentifier("settingsCodemodeSaving")
            ),
            accessibilityIdentifier: "settingsCodemodeRow"
        )
        .accessibilityValue(Text(status.enabled ? "On" : "Off"))
    }
}

struct CodemodeFailureFootnote: View {
    let model: CodemodeModel

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        if model.changeFailed {
            Text(CodemodeCopy.failure)
                .hermesText(.rowSubtitle)
                .foregroundStyle(Color(theme.palette.destructive))
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.horizontal, SettingsHeroMetrics.isMac ? SettingsSurface.rowInset : PalMetrics.screenMargin + PalMetrics.rowInset - 3)
                .accessibilityIdentifier("settingsCodemodeFailure")
        }
    }
}
