import PalBotProfile
import PalDesign
import SwiftUI

struct BotModelsCard: View {
    let row: BotModelsRow
    let bot: BotRow?

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        let key = "botModels-\(row.name)"
        SettingsRowGroup(identifier: key) {
            header
            BotModelsValueRow(title: String(localized: "Chat model"), identifier: "\(key)-chatModel") {
                BotModelChip(text: row.chat.model)
            }
            BotModelsValueRow(title: String(localized: "Chat effort"), identifier: "\(key)-chatEffort") {
                BotEffortChip(text: row.chat.effort.map { _ in row.chat.effortText })
            }
            if let cloud = row.cloud {
                BotModelsValueRow(title: String(localized: "Cloud model"), identifier: "\(key)-cloudModel") {
                    BotModelChip(text: cloud.model)
                }
                BotModelsValueRow(title: String(localized: "Cloud effort"), identifier: "\(key)-cloudEffort") {
                    BotEffortChip(text: cloud.effort.map { _ in cloud.cloudEffortText })
                }
            }
        }
    }

    private var header: some View {
        HStack(spacing: SettingsRowMetrics.spacing) {
            if let bot {
                BotAvatarView(spec: bot.spec, size: SettingsRowMetrics.tile, mood: .idle)
                    .frame(width: SettingsRowMetrics.tile, height: SettingsRowMetrics.tile)
            }
            Text(row.displayName)
                .hermesText(.rowTitle)
                .fontWeight(.semibold)
                .foregroundStyle(Color(theme.palette.textPrimary))
                .lineLimit(1)
            Spacer(minLength: 0)
        }
        .padding(.horizontal, SettingsSurface.rowInset)
        .frame(minHeight: SettingsSurface.rowMinHeight)
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(.isHeader)
    }
}

private struct BotModelsValueRow<Chip: View>: View {
    let title: String
    let identifier: String
    @ViewBuilder let chip: Chip

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        HStack(spacing: SettingsRowMetrics.spacing) {
            Text(title)
                .hermesText(.rowTitle)
                .foregroundStyle(Color(theme.palette.textSecondary))
                .lineLimit(1)
                .layoutPriority(1)
            Spacer(minLength: 0)
            chip
        }
        .padding(.horizontal, SettingsSurface.rowInset)
        .frame(minHeight: SettingsSurface.rowMinHeight)
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier(identifier)
    }
}

private struct BotModelChip: View {
    let text: String?

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        Text(text ?? String(localized: "unknown"))
            .hermesText(.rowSubtitle)
            .monospaced(text != nil)
            .foregroundStyle(Color(text == nil ? theme.palette.textTertiary : theme.palette.textPrimary))
            .lineLimit(1)
            .truncationMode(.tail)
            .padding(.horizontal, 10)
            .padding(.vertical, 4)
            .modifier(BotChipBackground(isMissing: text == nil, shape: RoundedRectangle(cornerRadius: 8, style: .continuous)))
    }
}

private struct BotEffortChip: View {
    let text: String?

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        if let text {
            PalTag(text, tone: .accent)
        } else {
            Text(String(localized: "unknown"))
                .font(.caption.weight(.medium))
                .foregroundStyle(Color(theme.palette.textTertiary))
                .padding(.horizontal, 9)
                .padding(.vertical, 3)
                .modifier(BotChipBackground(isMissing: true, shape: Capsule()))
        }
    }
}

private struct BotChipBackground<S: InsettableShape>: ViewModifier {
    let isMissing: Bool
    let shape: S

    @Environment(\.hermesTheme) private var theme

    func body(content: Content) -> some View {
        if isMissing {
            content.overlay(shape.strokeBorder(Color(theme.palette.textTertiary), style: StrokeStyle(lineWidth: 1, dash: [3, 3])))
        } else {
            content.background(PalTokens.control, in: shape)
        }
    }
}
