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

    var body: some View {
        switch model.phase {
        case .hidden:
            EmptyView()
        case .ready(let status):
            SettingsRow.toggle(
                CodemodeCopy.title,
                subtitle: status.available ? CodemodeCopy.subtitle : CodemodeCopy.blockedSubtitle,
                isOn: Binding(
                    get: { status.enabled },
                    set: { enabled in Task { await model.set(enabled, api: api) } }
                ),
                accessibilityIdentifier: "settingsCodemodeToggle"
            )
            .disabled(!status.available && !status.enabled)
        case .saving(let status):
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
                .padding(.horizontal, PalMetrics.screenMargin + PalMetrics.rowInset - 3)
                .accessibilityIdentifier("settingsCodemodeFailure")
        }
    }
}
