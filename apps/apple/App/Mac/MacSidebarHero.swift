#if os(macOS)
import PalDesign
import PalDiagnostics
import PalRoster
import SwiftUI

struct MacHeroGrid: View {
    let bots: [BotRow]
    let roster: RosterModel
    let router: AppRouter

    private static let perRow = 3

    var body: some View {
        VStack(spacing: 8) {
            ForEach(Array(stride(from: 0, to: bots.count, by: Self.perRow)), id: \.self) { start in
                HStack(alignment: .top, spacing: 12) {
                    ForEach(bots[start..<min(start + Self.perRow, bots.count)]) { bot in
                        MacPrimaryTile(bot: bot, roster: roster, router: router)
                    }
                }
            }
        }
        .frame(maxWidth: .infinity)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("pinnedHero")
    }
}

private struct MacPrimaryTile: View {
    let bot: BotRow
    let roster: RosterModel
    let router: AppRouter

    @State private var hovering = false

    private var isSelected: Bool { router.currentBotName == bot.name }

    var body: some View {
        // swiftlint:disable:next redundant_discardable_let
        let _ = PalPerf.event("roster.row.body")
        let activity = roster.activity(for: bot.name)
        Button { router.openChat(botName: bot.name) } label: {
            VStack(spacing: 4) {
                AvatarBadge(diameter: MacMetrics.heroAvatar, showsPrimaryBadge: bot.isPrimary, accessibilityIdentifier: "heroAvatar-\(bot.name)") {
                    BotAvatarView(spec: bot.spec, size: MacMetrics.heroAvatar * 1.25, mood: roster.avatarMood(for: bot.name))
                        .opacity(activity.avatarOpacity)
                }
                .frame(width: MacMetrics.heroAvatar, height: MacMetrics.heroAvatar)
                .overlay(alignment: .topTrailing) { MacUnreadDot(bot: bot) }
                Text(bot.displayName)
                    .hermesText(.heroName)
                    .fontWeight(isSelected ? .semibold : .regular)
                    .foregroundStyle(isSelected ? PalTokens.textPrimary : PalTokens.textSecondary)
                    .lineLimit(1)
            }
            .padding(.vertical, 4)
            .frame(width: MacMetrics.heroTileWidth)
            .background(hovering ? PalTokens.hover : Color.clear, in: RoundedRectangle(cornerRadius: 8, style: .continuous))
            .contentShape(RoundedRectangle(cornerRadius: 8, style: .continuous))
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(Text(MacBotAccessibility.label(bot)))
            .accessibilityAddTraits(isSelected ? .isSelected : [])
        }
        .buttonStyle(.plain)
        .onHover { hovering = $0 }
        .botContextMenu(bot, roster: roster, router: router)
        .accessibilityIdentifier("botRow-\(bot.name)")
        .accessibilityValue(Text(activity.accessibilityValue))
    }
}
#endif
