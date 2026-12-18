import PalChat
import PalDesign
import SwiftUI

struct MentionBot: Identifiable {
    let candidate: MentionCandidate
    let spec: BotAvatarSpec

    var id: String { candidate.id }

    init(_ row: BotRow) {
        candidate = MentionCandidate(id: row.name, displayName: row.displayName, handle: row.name)
        spec = row.spec
    }
}

enum MentionEmptyState {
    case noOthers
    case noMatch
    case allTagged

    var title: LocalizedStringKey {
        switch self {
        case .noOthers: "No other bots yet"
        case .noMatch: "No bots match"
        case .allTagged: "All bots are tagged"
        }
    }
}

struct MentionMenuPresentation {
    let bots: [MentionBot]
    let empty: MentionEmptyState?
    let selection: MentionBot.ID?
    let pick: (MentionBot) -> Void
    let composer: Anchor<CGRect>
}

struct MentionMenuKey: PreferenceKey {
    static var defaultValue: MentionMenuPresentation? { nil }
    static func reduce(value: inout MentionMenuPresentation?, nextValue: () -> MentionMenuPresentation?) {
        value = nextValue() ?? value
    }
}

extension View {
    func mentionMenuOverlay() -> some View {
        overlayPreferenceValue(MentionMenuKey.self) { presentation in
            GeometryReader { proxy in
                if let presentation {
                    let composer = proxy[presentation.composer]
                    MentionMenu(bots: presentation.bots, empty: presentation.empty, selection: presentation.selection, pick: presentation.pick)
                        .frame(width: composer.width, height: max(composer.minY - 8, 0), alignment: .bottom)
                        .offset(x: composer.minX)
                }
            }
        }
    }
}

struct MentionMenu: View {
    let bots: [MentionBot]
    let empty: MentionEmptyState?
    let selection: MentionBot.ID?
    let pick: (MentionBot) -> Void

    @Environment(\.horizontalSizeClass) private var sizeClass

    private var isCompact: Bool { sizeClass == .compact }

    var body: some View {
        PalGlassContainer {
            VStack(spacing: 0) {
                if let empty {
                    Text(empty.title)
                        .font(.system(size: 14))
                        .foregroundStyle(PalTokens.textTertiary)
                        .frame(maxWidth: .infinity)
                        .padding(.horizontal, 12)
                        .padding(.vertical, 14)
                        .accessibilityIdentifier("mentionPickerEmpty")
                } else {
                    list
                }
                if !isCompact { KeyHints(hints: [(key: "↑↓", title: "Move"), (key: "⏎ ⇥", title: "Tag"), (key: "esc", title: "Close")]) }
            }
            .padding(6)
            .palGlass(RoundedRectangle(cornerRadius: 16, style: .continuous), interactive: false)
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("mentionPicker")
    }

    private var list: some View {
        ScrollViewReader { proxy in
            ScrollView {
                LazyVStack(spacing: 0) {
                    ForEach(bots) { bot in
                        MentionRow(bot: bot, isSelected: bot.id == selection)
                            .id(bot.id)
                            .onTapGesture { pick(bot) }
                            .accessibilityIdentifier("mentionItem-\(bot.id)")
                    }
                }
            }
            .frame(maxHeight: 258)
            .fixedSize(horizontal: false, vertical: true)
            .scrollBounceBehavior(.basedOnSize)
            .palSoftScrollEdge(for: .bottom)
            .onChange(of: selection) { _, id in
                if let id { proxy.scrollTo(id) }
            }
        }
    }
}

private struct MentionRow: View {
    let bot: MentionBot
    let isSelected: Bool

    @State private var hovering = false

    private var avatarSize: CGFloat { PlatformVariant.pick(mac: 24, iOS: 32) }

    var body: some View {
        HStack(spacing: 12) {
            BotAvatarView(spec: bot.spec, size: avatarSize * 1.15, animated: false)
                .frame(width: avatarSize, height: avatarSize)
            Text(verbatim: bot.candidate.displayName)
                .font(.system(size: PlatformVariant.pick(mac: 14, iOS: 15), weight: .medium))
                .foregroundStyle(PalTokens.textPrimary)
                .lineLimit(1)
                .truncationMode(.tail)
            Spacer(minLength: 0)
        }
        .padding(.horizontal, 10)
        .frame(minHeight: PlatformVariant.pick(mac: 30, iOS: 44))
        .background(rowFill, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
        .contentShape(Rectangle())
        .onHover { hovering = $0 }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(Text(verbatim: bot.candidate.displayName))
        .accessibilityAddTraits(isSelected ? [.isButton, .isSelected] : .isButton)
    }

    private var rowFill: Color {
        isSelected ? PalTokens.selected : (hovering ? PalTokens.hover : .clear)
    }
}
