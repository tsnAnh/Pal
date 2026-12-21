import PalDesign
import SwiftUI

struct SettingsTileRow: View {
    enum Accessory {
        case none
        case chevron
        case external
        case spinner
        case toggle(Binding<Bool>)
    }

    let title: String
    let symbol: String
    var subtitle: String?
    var value: String?
    var accessory = Accessory.none
    var role = SettingsRow.Role.standard
    var tileFill: Color?
    var tileGlyph: Color?
    let identifier: String
    var action: (() -> Void)?

    @Environment(\.hermesTheme) private var theme
    @Environment(\.isEnabled) private var isEnabled

    private var titleColor: Color {
        role == .destructive ? Color(theme.palette.destructive) : PalTokens.textPrimary
    }

    private var minimumHeight: CGFloat { SettingsHeroMetrics.isMac ? 44 : PalMetrics.insetGroupRowHeight }

    var body: some View {
        if case .toggle = accessory {
            content.accessibilityElement(children: .contain)
        } else if let action {
            Button(action: action) { content }
                .buttonStyle(.plain)
                .opacity(isEnabled ? 1 : 0.45)
                .accessibilityIdentifier(identifier)
        } else {
            content
                .accessibilityElement(children: .combine)
                .accessibilityIdentifier(identifier)
        }
    }

    private var content: some View {
        HStack(spacing: 12) {
            SettingsIconTile(symbol: symbol, fill: tileFill, glyph: tileGlyph)
            VStack(alignment: .leading, spacing: 2) {
                Text(title)
                    .hermesText(.rowTitle)
                    .foregroundStyle(titleColor)
                    .fixedSize(horizontal: false, vertical: true)
                if let subtitle {
                    Text(subtitle)
                        .hermesText(.rowSubtitle)
                        .foregroundStyle(PalTokens.textSecondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            if let value {
                Text(value)
                    .hermesText(.rowValue)
                    .foregroundStyle(PalTokens.textSecondary)
                    .multilineTextAlignment(.trailing)
            }
            accessoryView
        }
        .padding(.horizontal, SettingsSurface.rowInset)
        .padding(.vertical, subtitle == nil ? 0 : 8)
        .frame(minHeight: minimumHeight)
        .contentShape(Rectangle())
    }

    @ViewBuilder
    private var accessoryView: some View {
        switch accessory {
        case .none:
            EmptyView()
        case .chevron:
            PalIcon("chevron.right", ink: .tertiary).font(.ramp(iOS: .subheadline, mac: .caption)).accessibilityHidden(true)
        case .external:
            PalIcon("arrow.up.right", ink: .tertiary).font(.ramp(iOS: .subheadline, mac: .caption)).accessibilityHidden(true)
        case .spinner:
            ProgressView().controlSize(.small)
        case .toggle(let isOn):
            Toggle(title, isOn: isOn)
                .labelsHidden()
                .palSwitch()
                .controlSize(SettingsHeroMetrics.isMac ? .small : .regular)
                .accessibilityIdentifier(identifier)
        }
    }
}

struct SettingsNavigateRow: View {
    let title: String
    var value: String?
    let identifier: String
    let action: () -> Void

    var body: some View {
        #if os(macOS)
        Button(action: action) {
            MacRow(title: title, identifier: identifier) {
                HStack(spacing: 6) {
                    if let value {
                        Text(value).font(.subheadline).foregroundStyle(PalTokens.textSecondary)
                    }
                    PalIcon("chevron.right", ink: .tertiary).font(.caption).accessibilityHidden(true)
                }
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        #else
        SettingsRow.navigate(title, value: value, accessibilityIdentifier: identifier, action: action)
        #endif
    }
}

struct SettingsToggleRow: View {
    let title: String
    var subtitle: String?
    let isOn: Binding<Bool>
    let identifier: String

    var body: some View {
        #if os(macOS)
        MacRow(title: title, subtitle: subtitle, identifier: "\(identifier)Row") {
            Toggle(title, isOn: isOn)
                .labelsHidden()
                .palSwitch()
                .accessibilityIdentifier(identifier)
        }
        #else
        SettingsRow.toggle(title, subtitle: subtitle, isOn: isOn, accessibilityIdentifier: identifier)
        #endif
    }
}

struct SettingsTagRow: View {
    let title: String
    let tag: String
    var tone = SettingsTone.quiet
    let identifier: String

    var body: some View {
        #if os(macOS)
        MacRow(title: title, identifier: identifier) { SettingsTag(text: tag, tone: tone) }
        #else
        SettingsRow(title: title, valueView: AnyView(SettingsTag(text: tag, tone: tone)), accessibilityIdentifier: identifier)
        #endif
    }
}
