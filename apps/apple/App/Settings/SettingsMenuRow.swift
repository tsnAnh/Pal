import PalDesign
import SwiftUI

struct SettingsMenuOption<Value: Hashable>: Identifiable {
    let value: Value
    let label: String

    var id: Value { value }
}

struct SettingsMenuRow<Value: Hashable>: View {
    let title: String
    let current: String
    let options: [SettingsMenuOption<Value>]
    let selection: Binding<Value>
    let identifier: String

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        SettingsPlainRow(title: title) {
            Menu {
                Picker(title, selection: selection) {
                    ForEach(options) { option in Text(option.label).tag(option.value) }
                }
                .pickerStyle(.inline)
                .labelsHidden()
            } label: {
                HStack(spacing: 4) {
                    Text(current)
                        .hermesText(.rowValue)
                        .lineLimit(1)
                        .truncationMode(.tail)
                    PalIcon("chevron.up.chevron.down", ink: .tertiary)
                        .font(.caption2.weight(.semibold))
                }
                .foregroundStyle(Color(theme.palette.textSecondary))
                .contentShape(Rectangle())
            }
            .menuStyle(.button)
            .buttonStyle(.plain)
            .menuIndicator(.hidden)
            .accessibilityLabel(Text(title))
            .accessibilityValue(Text(current))
            .accessibilityIdentifier(identifier)
        }
    }
}
