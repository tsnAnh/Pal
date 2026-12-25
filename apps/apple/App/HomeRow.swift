import PalDesign
import PalRoster
import SwiftUI

struct HomeRowButtonStyle: ButtonStyle { // glass-lint: ok
    var radius: CGFloat = 0

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .background(
                configuration.isPressed ? PalTokens.selected : Color.clear,
                in: RoundedRectangle(cornerRadius: radius, style: .continuous)
            )
            .contentShape(RoundedRectangle(cornerRadius: radius, style: .continuous))
    }
}

private struct HomeRowDivider: ViewModifier {
    let shows: Bool

    @Environment(\.dynamicTypeSize) private var typeSize

    func body(content: Content) -> some View {
        content.overlay(alignment: .top) {
            if shows {
                PalHairline()
                    .padding(.leading, typeSize.isAccessibilitySize ? PalMetrics.homeRowInset : PalMetrics.homeRowDividerInset)
                    .accessibilityHidden(true)
            }
        }
    }
}

extension View {
    func homeRowDivider(_ shows: Bool) -> some View {
        modifier(HomeRowDivider(shows: shows))
    }
}

struct HomeRow: View {
    let bot: BotRow
    let activity: BotActivity
    let mood: AvatarMood
    var dense = false

    @Environment(\.hermesTheme) private var theme
    @Environment(\.dynamicTypeSize) private var typeSize

    private var stacks: Bool { typeSize.isAccessibilitySize }

    var body: some View {
        Group {
            if stacks {
                VStack(alignment: .leading, spacing: 8) {
                    BotRowAvatar(bot: bot, activity: activity, mood: mood, dense: dense)
                    VStack(alignment: .leading, spacing: 4) {
                        name
                        HStack(spacing: 8) {
                            time
                            unreadDot
                        }
                        preview
                    }
                }
            } else {
                HStack(alignment: hasPreview ? .top : .center, spacing: PalMetrics.homeRowGap) {
                    BotRowAvatar(bot: bot, activity: activity, mood: mood, dense: dense)
                    VStack(alignment: .leading, spacing: PalMetrics.homeRowTextGap) {
                        HStack(alignment: .firstTextBaseline, spacing: 8) {
                            name
                            Spacer(minLength: 0)
                            time
                        }
                        preview
                    }
                    .padding(.trailing, bot.isUnread ? PalMetrics.unreadDotDiameter + PalMetrics.homeRowGap : 0)
                }
                .overlay(alignment: .trailing) { unreadDot }
            }
        }
        .padding(.horizontal, PalMetrics.homeRowInset)
        .padding(.vertical, PalMetrics.homeRowVerticalPadding)
        .frame(maxWidth: .infinity, minHeight: dense ? PalMetrics.denseHomeRowPitch : PalMetrics.homeRowPitch, alignment: .leading)
        .contentShape(Rectangle())
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(Text(accessibilityText))
    }

    private var name: some View {
        Text(bot.displayName)
            .hermesText(.botName)
            .foregroundStyle(PalTokens.textPrimary)
            .lineLimit(stacks ? nil : 1)
            .fixedSize(horizontal: false, vertical: stacks)
    }

    @ViewBuilder
    private var time: some View {
        if let lastActive = bot.lastActive {
            Text(RosterTimestamp.label(for: lastActive))
                .hermesText(.timestamp)
                .foregroundStyle(PalTokens.textSecondary)
                .lineLimit(1)
        }
    }

    @ViewBuilder
    private var unreadDot: some View {
        if bot.isUnread {
            Circle()
                .fill(Color(theme.palette.accentBlue))
                .frame(width: PalMetrics.unreadDotDiameter, height: PalMetrics.unreadDotDiameter)
                .accessibilityHidden(true)
        }
    }

    private var hasPreview: Bool { PreviewLine.hasContent(bot: bot, activity: activity) }

    @ViewBuilder
    private var preview: some View {
        if hasPreview {
            PreviewLine(bot: bot, activity: activity, lineLimit: stacks ? 3 : 2)
        }
    }

    private var accessibilityText: String {
        var parts = [bot.displayName]
        if bot.isUnread { parts.append(String(localized: "unread")) }
        if bot.isPrimary { parts.append(String(localized: "primary bot")) }
        if !bot.preview.text.isEmpty { parts.append(bot.preview.text) }
        if let lastActive = bot.lastActive { parts.append(RosterTimestamp.label(for: lastActive)) }
        return parts.joined(separator: ", ")
    }
}

struct BotRowAvatar: View {
    let bot: BotRow
    let activity: BotActivity
    let mood: AvatarMood
    var showsPrimaryBadge = true
    var dense = false

    @Environment(\.hermesTheme) private var theme

    private var slot: CGFloat { dense ? PalMetrics.denseHomeRowAvatarSlot : PalMetrics.homeRowAvatarSlot }
    private var frame: CGFloat { dense ? PalMetrics.denseHomeRowAvatarFrame : PalMetrics.homeRowAvatarFrame }

    var body: some View {
        AvatarBadge(
            diameter: slot,
            showsPrimaryBadge: bot.isPrimary && showsPrimaryBadge,
            accessibilityIdentifier: "rowAvatar-\(bot.name)"
        ) {
            BotAvatarView(spec: bot.spec, size: frame, mood: mood, sharesSlot: true)
                .opacity(activity.avatarOpacity)
        }
        .frame(width: slot, height: slot)
        .overlay(alignment: .bottomTrailing) {
            if activity == .working {
                Circle()
                    .fill(Color(theme.palette.workingDot))
                    .frame(width: 13, height: 13)
                    .accessibilityHidden(true)
            }
        }
    }
}

struct PreviewLine: View {
    let bot: BotRow
    let activity: BotActivity
    var lineLimit = 1

    @Environment(\.hermesTheme) private var theme

    static func hasContent(bot: BotRow, activity: BotActivity) -> Bool {
        if activity.glyph != nil || !bot.preview.text.isEmpty { return true }
        if case .fromBot = bot.preview.kind { return true }
        return false
    }

    private struct Glyph {
        let name: String
        let color: Color
        let label: LocalizedStringKey
    }

    private var glyph: Glyph? {
        if let glyph = activity.glyph { return Glyph(name: glyph.systemName, color: glyph.color, label: glyph.label) }
        if case .fromBot = bot.preview.kind {
            return Glyph(name: "person.bubble", color: Color(theme.palette.textSecondary), label: "Message from another bot")
        }
        return nil
    }

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            if let glyph {
                PalIcon(glyph.name, ink: .custom(glyph.color))
                    .hermesText(.botPreview)
                    .accessibilityLabel(Text(glyph.label))
            }
            Text(bot.preview.text.isEmpty ? " " : bot.preview.text)
                .hermesText(.botPreview)
                .foregroundStyle(PalTokens.textSecondary)
                .lineLimit(lineLimit)
        }
        .reportMasked()
    }
}
