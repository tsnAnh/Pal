import PalChat
import PalConnect
import PalDesign
import PalRoster
import SwiftUI

struct ChatBotScope: ViewModifier {
    let model: ChatModel
    let intake: IntakeHandler

    @Environment(ActionAutoApprove.self) private var autoApprove

    func body(content: Content) -> some View {
        content
            .attachmentIntake(botName: model.bot.displayName, accent: model.chatAccent, intake: intake)
            .environment(\.chatAccent, model.chatAccent)
            .task(id: model.bot.conversationID) { await autoApprove.load(sessionID: model.bot.conversationID) }
    }
}

struct ChatTitleButton: View {
    let model: ChatModel
    let router: AppRouter

    var body: some View {
        Button { router.perform(.viewProfile, botName: model.bot.name, zooms: true) } label: {
            BotCapsule(bot: model.bot, activity: model.activity, mood: model.avatarMood)
        }
        .buttonStyle(.plain)
        .zoomSource(.botProfile(botName: model.bot.name))
        .disabled(!router.supports(.viewProfile))
        .accessibilityHint(Text("Shows this bot's profile"))
        .accessibilityIdentifier("chatTitle")
    }
}

enum ChatMenuItem: CaseIterable, Identifiable {
    case find
    case shareTemplate

    var id: Self { self }

    var title: String {
        switch self {
        case .find: String(localized: "Find in Chat")
        case .shareTemplate: String(localized: "Share as Template…")
        }
    }

    var symbol: String {
        switch self {
        case .find: "magnifyingglass"
        case .shareTemplate: "square.and.arrow.up"
        }
    }

    var identifier: String {
        switch self {
        case .find: "chatMenuFind"
        case .shareTemplate: "chatMenuShareTemplate"
        }
    }

    @MainActor
    func isAvailable(in router: AppRouter) -> Bool {
        switch self {
        case .find: true
        case .shareTemplate: router.supports(.shareAsTemplate)
        }
    }

    @MainActor
    static func available(in router: AppRouter) -> [ChatMenuItem] {
        allCases.filter { $0.isAvailable(in: router) }
    }
}

struct ChatOptionsMenu: View {
    let model: ChatModel
    let router: AppRouter
    var focused: FocusState<Bool>.Binding

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        Menu {
            if router.supports(.viewProfile) {
                Button { router.perform(.viewProfile, botName: model.bot.name) } label: {
                    Label("View Profile", palIcon: "person.crop.circle")
                }
                .accessibilityIdentifier("chatMenuViewProfile")
            }
            ForEach(ChatMenuItem.available(in: router)) { item in
                Button { perform(item) } label: {
                    Label(item.title, palIcon: item.symbol)
                }
                .accessibilityIdentifier(item.identifier)
            }
        } label: {
            PalIcon("ellipsis")
                .accessibilityLabel(Text("Chat options"))
        }
        .tint(Color(theme.palette.textPrimary))
        .accessibilityIdentifier("chatMenuButton")
    }

    private func perform(_ item: ChatMenuItem) {
        switch item {
        case .find:
            focused.wrappedValue = false
            model.beginFinding()
        case .shareTemplate:
            router.perform(.shareAsTemplate, botName: model.bot.name)
        }
    }
}

#if os(macOS)
struct ChatMacHeaderHost: View {
    let model: ChatModel
    let router: AppRouter

    var body: some View {
        MacChatHeader(bot: model.bot, router: router, activity: model.activity, mood: model.avatarMood)
    }
}
#endif

private struct BotCapsule: View {
    @Environment(\.hermesTheme) private var theme

    let bot: BotRow
    let activity: BotActivity
    let mood: AvatarMood

    var body: some View {
        HStack(spacing: 9) {
            BotAvatarView(spec: bot.spec, size: ChatMetrics.headerAvatarSize, mood: mood)
                .opacity(activity.avatarOpacity)
            Text(bot.displayName)
                .hermesText(.botName)
                .foregroundStyle(Color(theme.palette.textPrimary))
                .lineLimit(1)
        }
        .padding(.horizontal, 13)
        .frame(height: ChatMetrics.headerButtonDiameter)
        .palGlass(Capsule(), interactive: true)
        .contentShape(Capsule())
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(Text(bot.displayName))
        .accessibilityValue(Text(activity.accessibilityValue))
    }
}
