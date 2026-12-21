import PalDesign
import SwiftUI

enum ProviderRowMetrics {
    static let spacing: CGFloat = 12

    static var textColumnInset: CGFloat {
        SettingsSurface.rowInset + BrandLogoTileSize.row.points + spacing
    }
}

struct ProviderDivider: View {
    @Environment(\.hermesTheme) private var theme

    var body: some View {
        Rectangle()
            .fill(Color(theme.palette.separator))
            .frame(height: PalMetrics.separatorThickness)
            .padding(.horizontal, SettingsSurface.rowInset)
            .accessibilityHidden(true)
    }
}

struct ProviderTextButton: View {
    let title: String
    var isDestructive = false
    var leadingInset = SettingsSurface.rowInset
    let identifier: String
    let action: () -> Void

    @Environment(\.hermesTheme) private var theme
    @Environment(\.isEnabled) private var isEnabled

    var body: some View {
        Button(action: action) {
            Text(title)
                .hermesText(.rowTitle)
                .foregroundStyle(Color(isDestructive ? theme.palette.destructive : theme.palette.textPrimary))
                .opacity(isEnabled ? 1 : 0.4)
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.leading, leadingInset)
                .padding(.trailing, SettingsSurface.rowInset)
                .frame(minHeight: PalMetrics.rowMinimumHeight)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityIdentifier(identifier)
    }
}
