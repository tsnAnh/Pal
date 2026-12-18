#if os(macOS)
import PalDesign
import PalRoster
import SwiftUI

struct MacChatHeader: View {
    let bot: BotRow
    let activity: BotActivity
    let mood: AvatarMood

    @Environment(MacShell.self) private var shell
    @Environment(\.macWindowControlsInset) private var leadingInset

    var body: some View {
        HStack(spacing: 12) {
            Button { shell.showProfile() } label: {
                HStack(spacing: 8) {
                    BotAvatarView(spec: bot.spec, size: 20 * 1.15, mood: mood)
                        .frame(width: 20, height: 20)
                        .opacity(activity.avatarOpacity)
                    VStack(alignment: .leading, spacing: 0) {
                        Text(bot.displayName)
                            .font(.headline)
                            .foregroundStyle(PalTokens.textPrimary)
                            .lineLimit(1)
                        MacChatStatus(activity: activity)
                    }
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .help(String(localized: "Bot profile"))
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(Text(bot.displayName))
            .accessibilityValue(Text(activity.accessibilityValue))
            .accessibilityHint(Text("Shows this bot's profile"))
            .accessibilityIdentifier("chatTitle")
            Spacer(minLength: 0)
            MacToolbarButton(
                systemName: "sidebar.right", label: String(localized: "Details"), identifier: "detailsToggle",
                isOn: shell.showsDetails
            ) { shell.toggleDetails() }
        }
        .padding(.leading, 20 + leadingInset)
        .padding(.trailing, 12)
        .frame(height: MacMetrics.topBarHeight)
        .background(PalTokens.content)
        .paneOverflowProbe("chat.header")
    }
}

private struct MacChatStatus: View {
    let activity: BotActivity

    @Environment(\.hermesTheme) private var theme

    private var label: LocalizedStringKey {
        switch activity {
        case .offline: "Offline"
        case .idle: "Online"
        case .working: "Working"
        case .needsInput: "Waiting for your answer"
        }
    }

    var body: some View {
        HStack(spacing: 4) {
            Circle()
                .fill(activity == .offline ? PalTokens.textTertiary : Color(theme.palette.workingDot))
                .frame(width: 6, height: 6)
            Text(label)
                .font(.subheadline)
                .foregroundStyle(PalTokens.textSecondary)
                .lineLimit(1)
        }
        .accessibilityHidden(true)
    }
}

struct MacChatActions: ViewModifier {
    let find: () -> Void
    let focusComposer: () -> Void

    @Environment(MacShell.self) private var shell

    func body(content: Content) -> some View {
        content
            .onChange(of: shell.findToken) { find() }
            .onChange(of: shell.composerFocusToken) { focusComposer() }
    }
}
#endif
