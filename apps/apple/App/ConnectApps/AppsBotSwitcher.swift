import PalDesign
import SwiftUI

struct AppsBotSwitcher: View {
    let bots: [BotRow]
    let selected: String?
    var leadingMargin = AppsMetrics.margin
    let select: (BotRow) -> Void

    var body: some View {
        ScrollViewReader { proxy in
            ScrollView(.horizontal) {
                HStack(spacing: 6) {
                    ForEach(bots) { bot in AppsBotPill(bot: bot, isSelected: bot.name == selected) { select(bot) } }
                }
            }
            .contentMargins(.leading, leadingMargin, for: .scrollContent)
            .contentMargins(.trailing, AppsMetrics.margin, for: .scrollContent)
            .scrollIndicators(.hidden)
            #if os(macOS)
            .defaultScrollAnchor(.trailing)
            #endif
            .palHorizontalEdgeFade(width: 30)
            .onAppear { reveal(proxy, animated: false) }
            .onChange(of: selected) { reveal(proxy, animated: true) }
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("appsBotSwitcher")
    }

    private func reveal(_ proxy: ScrollViewProxy, animated: Bool) {
        guard let selected else { return }
        if animated {
            withAnimation(.easeInOut(duration: 0.2)) { proxy.scrollTo(selected, anchor: .center) }
        } else {
            proxy.scrollTo(selected, anchor: .center)
        }
    }
}

private struct AppsBotPill: View {
    let bot: BotRow
    let isSelected: Bool
    let action: () -> Void

    @ScaledMetric(relativeTo: .subheadline) private var height = AppsMetrics.pillHeight
    @ScaledMetric(relativeTo: .subheadline) private var avatar = AppsMetrics.pillAvatar
    @ScaledMetric(relativeTo: .subheadline) private var maxWidth = AppsMetrics.pillMaxWidth

    var body: some View {
        Button(action: action) {
            HStack(spacing: 7) {
                BotAvatarView(spec: bot.spec, size: avatar, animated: false)
                Text(bot.displayName)
                    .font(AppsMetrics.pillFont.weight(isSelected ? .semibold : .regular))
                    .foregroundStyle(isSelected ? PalTokens.textPrimary : PalTokens.textSecondary)
                    .lineLimit(1)
                    .truncationMode(.tail)
            }
            .padding(.leading, 5)
            .padding(.trailing, 14)
            .frame(height: height)
            .frame(maxWidth: maxWidth)
            .background(isSelected ? PalTokens.selected : PalTokens.chipFill, in: Capsule())
            .overlay { if isSelected { Capsule().strokeBorder(PalTokens.borderStrong, lineWidth: 1) } }
            .contentShape(Capsule())
        }
        .buttonStyle(.plain)
        .accessibilityAddTraits(isSelected ? .isSelected : [])
        .accessibilityIdentifier("appsBot-\(bot.name)")
    }
}
