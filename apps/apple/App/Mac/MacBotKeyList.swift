#if os(macOS)
import PalBotProfile
import PalDesign
import SwiftUI

struct MacBotKeyList: View {
    let group: BotKeyGroup
    let open: (BotKeyRow) -> Void

    var body: some View {
        SettingsRowGroup(identifier: "botKeysGroup-\(group.id)") {
            ForEach(group.keys) { row in
                Button { open(row) } label: {
                    SettingsPlainRow(title: row.label, subtitle: row.name, monospacedSubtitle: true) {
                        Text(row.isSet ? String(localized: "Set") : String(localized: "Not set"))
                            .hermesText(.rowValue)
                            .foregroundStyle(PalTokens.textSecondary)
                        PalIcon("chevron.right", ink: .tertiary)
                            .font(.ramp(iOS: .subheadline, mac: .title3))
                            .accessibilityHidden(true)
                    }
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityIdentifier("botKeysRow-\(row.name)")
            }
        }
    }
}
#endif
