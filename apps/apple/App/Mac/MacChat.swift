#if os(macOS)
import PalDesign
import PalRoster
import PalSettings
import SwiftUI

struct MacChatHeader: View {
    let bot: BotRow
    let router: AppRouter
    let activity: BotActivity
    let mood: AvatarMood

    @Environment(MacShell.self) private var shell
    @Environment(ShortcutStore.self) private var shortcuts
    @Environment(\.macWindowControlsInset) private var leadingInset
    @Environment(PullRequestInspection.self) private var pullRequests: PullRequestInspection?
    @State private var optionsFrame = CGRect.zero

    var body: some View {
        HStack(spacing: 12) {
            Button {
                pullRequests?.close()
                shell.showDetails()
            } label: {
                HStack(spacing: 8) {
                    BotAvatarView(spec: bot.spec, size: 20 * 1.15, mood: mood)
                        .frame(width: 20, height: 20)
                        .opacity(activity.avatarOpacity)
                    VStack(alignment: .leading, spacing: 0) {
                        Text(bot.displayName)
                            .font(.headline)
                            .foregroundStyle(PalTokens.textPrimary)
                            .lineLimit(1)
                        BotStatusLine(activity: activity).accessibilityHidden(true)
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
                systemName: "ellipsis", label: String(localized: "Chat options"), identifier: "chatMenuButton",
                isOn: shell.chatMenu != nil
            ) { toggleOptions() }
            .onGeometryChange(for: CGRect.self) { $0.frame(in: .global) } action: { optionsFrame = $0 }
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

    private func toggleOptions() {
        guard shell.chatMenu == nil else {
            shell.chatMenu = nil
            return
        }
        shell.chatMenu = MacChatMenuRequest(
            anchor: CGPoint(x: optionsFrame.maxX - MacMenuMetrics.width, y: optionsFrame.maxY + 4),
            items: ChatMenuItem.available(in: router).map(popupItem)
        )
    }

    private func popupItem(_ item: ChatMenuItem) -> MacPopupItem {
        switch item {
        case .find:
            let chord = shortcuts.chord(for: .findInChat)?.glyphs.joined()
            return MacPopupItem(title: item.title, symbol: item.symbol, identifier: item.identifier, value: chord) { shell.beginFind() }
        case .shareTemplate:
            return MacPopupItem(title: item.title, symbol: item.symbol, identifier: item.identifier) {
                router.perform(.shareAsTemplate, botName: bot.name)
            }
        }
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
