import PalDesign
import SwiftUI

enum SettingsRowMetrics {
    static let tile: CGFloat = 30
    static let spacing: CGFloat = 12
}

extension SettingsSurface {
    #if os(macOS)
    static let rowMinHeight: CGFloat = 44
    static let noticeInset: CGFloat = 13
    #else
    static let rowMinHeight = PalMetrics.rowMinimumHeight
    static let noticeInset = PalMetrics.screenMargin + PalMetrics.rowInset - 3
    #endif
}

struct SettingsRowGroup<Content: View>: View {
    let identifier: String
    @ViewBuilder let content: Content

    var body: some View {
        #if os(macOS)
        MacCard(identifier: identifier) {
            Group(subviews: content) { rows in
                ForEach(rows) { row in
                    if row.id != rows.first?.id {
                        Rectangle()
                            .fill(PalTokens.hairline)
                            .frame(height: PalMetrics.separatorThickness)
                            .padding(.horizontal, SettingsSurface.rowInset)
                            .accessibilityHidden(true)
                    }
                    row
                }
            }
        }
        #else
        GroupedCard(accessibilityIdentifier: identifier) { content }
            .environment(\.groupedCardDividers, true)
        #endif
    }
}

enum SettingsNotice: Equatable {
    case info(String)
    case failure(String)
}

struct SettingsNoticeLine: View {
    let notice: SettingsNotice
    let identifier: String

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        switch notice {
        case .info(let text):
            SettingsFootnote(text, identifier: identifier)
        case .failure(let text):
            Text(text)
                .hermesText(.rowSubtitle)
                .foregroundStyle(Color(theme.palette.destructive))
                .frame(maxWidth: .infinity, alignment: .leading)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.horizontal, SettingsSurface.noticeInset)
                .accessibilityIdentifier(identifier)
        }
    }
}

struct SettingsRowTile {
    let symbol: String
    var tone = PalTone.neutral
}

struct SettingsPlainRow<Trailing: View>: View {
    let title: String
    var subtitle: String?
    var monospacedSubtitle = false
    var isHeader = false
    var tile: SettingsRowTile?
    @ViewBuilder let trailing: Trailing

    @Environment(\.hermesTheme) private var theme
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    var body: some View {
        HStack(spacing: SettingsRowMetrics.spacing) {
            if let tile { PalIconTile(tile.symbol, size: SettingsRowMetrics.tile, tone: tile.tone) }
            VStack(alignment: .leading, spacing: PalMetrics.rowTextSpacing) {
                Text(title)
                    .hermesText(.rowTitle)
                    .fontWeight(isHeader ? .semibold : nil)
                    .foregroundStyle(Color(theme.palette.textPrimary))
                    .lineLimit(lineLimit)
                if let subtitle {
                    Text(subtitle)
                        .hermesText(.rowSubtitle)
                        .monospaced(monospacedSubtitle)
                        .foregroundStyle(Color(theme.palette.textSecondary))
                        .lineLimit(lineLimit)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            trailing
        }
        .padding(.horizontal, SettingsSurface.rowInset)
        .padding(.vertical, subtitle == nil ? 0 : 8)
        .frame(minHeight: SettingsSurface.rowMinHeight)
    }

    private var lineLimit: Int? { dynamicTypeSize.isAccessibilitySize ? nil : 1 }
}
