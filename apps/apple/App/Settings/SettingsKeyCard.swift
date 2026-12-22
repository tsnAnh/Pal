import PalDesign
import SwiftUI

struct SettingsKeyCard: View {
    let identifier: String
    let title: String
    var subtitle: String?
    var monospacedSubtitle = false
    var symbol: String?
    let isSet: Bool
    let canRemove: Bool
    let isBusy: Bool
    let setTitle: String
    let replaceTitle: String
    let removeTitle: String
    let notice: SettingsNotice?
    let set: () -> Void
    let remove: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: PalMetrics.captionToCardGap) {
            SettingsRowGroup(identifier: identifier) {
                SettingsPlainRow(
                    title: title, subtitle: subtitle, monospacedSubtitle: monospacedSubtitle,
                    tile: symbol.map { SettingsRowTile(symbol: $0) }
                ) {
                    PalTag(isSet ? String(localized: "Set") : String(localized: "Not set"), tone: isSet ? .good : .neutral)
                }
                .accessibilityElement(children: .combine)
                .accessibilityIdentifier("\(identifier)-state")
                SettingsKeyAction(
                    title: isSet ? replaceTitle : setTitle, isIndented: symbol != nil, isBusy: false,
                    identifier: "\(identifier)-set", action: set
                )
                .disabled(isBusy)
                if canRemove {
                    SettingsKeyAction(
                        title: removeTitle, isIndented: symbol != nil, isDestructive: true, isBusy: isBusy,
                        identifier: "\(identifier)-remove", action: remove
                    )
                    .disabled(isBusy)
                }
            }
            if let notice {
                SettingsNoticeLine(notice: notice, identifier: "\(identifier)-status")
            }
        }
    }
}

private struct SettingsKeyAction: View {
    let title: String
    var isIndented = false
    var isDestructive = false
    let isBusy: Bool
    let identifier: String
    let action: () -> Void

    @Environment(\.hermesTheme) private var theme
    @Environment(\.isEnabled) private var isEnabled

    var body: some View {
        Button(action: action) {
            HStack(spacing: SettingsRowMetrics.spacing) {
                if isIndented { Color.clear.frame(width: SettingsRowMetrics.tile, height: 1) }
                Text(title)
                    .hermesText(.rowTitle)
                    .foregroundStyle(Color(isDestructive ? theme.palette.destructive : theme.palette.textPrimary))
                Spacer(minLength: 0)
                if isBusy { ProgressView().controlSize(.small) }
            }
            .padding(.horizontal, SettingsSurface.rowInset)
            .frame(maxWidth: .infinity, minHeight: SettingsSurface.rowMinHeight, alignment: .leading)
            .contentShape(Rectangle())
            .opacity(isEnabled ? 1 : 0.5)
        }
        .buttonStyle(.plain)
        .accessibilityIdentifier(identifier)
    }
}
