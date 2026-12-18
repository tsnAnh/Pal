import PalDesign
import PalRoster
import SwiftUI

struct HomeView: View {
    @Bindable var roster: RosterModel
    let connection: ConnectionModel
    let router: AppRouter

    @Environment(\.scenePhase) private var scenePhase
    @Environment(\.hermesTheme) private var theme
    @Environment(RoomsModel.self) private var rooms
    @Environment(SettingsHub.self) private var hub

    var body: some View {
        ScrollView {
            LazyVStack(spacing: 0) {
                if !roster.pinned.isEmpty {
                    PinnedHero(roster: roster, router: router)
                        .padding(.top, PalMetrics.heroTopPadding)
                        .padding(.bottom, PalMetrics.heroRowSpacing)
                }
                SidebarRows(roster: roster, metrics: .phone, rowSpacing: 0, flat: roster.rows) { bot, dense in
                    HomeBotLink(bot: bot, roster: roster, router: router, dense: dense)
                }
                if rooms.isAvailable, !rooms.rooms.isEmpty {
                    RoomsHomeSection(rooms: rooms, roster: roster, router: router)
                        .padding(.top, 6)
                }
                if !roster.hiddenBots.isEmpty {
                    HiddenBotsSection(roster: roster, router: router)
                }
            }
            .padding(.horizontal, 8)
            .padding(.bottom, 24)
        }
        .palSoftScrollEdge(for: .top)
        .movesUpdatedBotsToTop(in: roster)
        .accessibilityIdentifier("rosterScreen")
        .toolbar {
            ToolbarItem(placement: .leadingBar) {
                Button { router.present(.settings) } label: {
                    UserAvatarView(
                        initial: hub.owner.initial(fallback: connection.userInitial), photo: hub.owner.photo, link: roster.link
                    )
                }
                .accessibilityLabel(Text("Account and settings"))
                .accessibilityIdentifier("userAvatarButton")
            }
            if router.capabilities.contains(.kanban) {
                ToolbarItem(placement: .trailingBar) {
                    Button { router.presentKanban() } label: {
                        PalIcon("rectangle.split.3x1")
                    }
                    .accessibilityLabel(Text("Pal Kanban"))
                    .accessibilityIdentifier("kanbanButton")
                }
                #if os(iOS)
                PalToolbarSpacer(placement: .trailingBar)
                #endif
            }
            if rooms.canCreate {
                ToolbarItem(placement: .trailingBar) {
                    Button { rooms.showsCreate = true } label: {
                        PalIcon("person.2")
                    }
                    .accessibilityLabel(Text("New Group Chat"))
                    .accessibilityIdentifier("createRoomButton")
                }
            }
            ToolbarItem(placement: .trailingBar) {
                Button { router.present(.createBot) } label: {
                    PalIcon("plus")
                }
                .accessibilityLabel(Text("Create New Bot"))
                .accessibilityIdentifier("createBotButton")
            }
        }
        .toolbarTitleDisplayMode(.inline)
        .palScreenBackground(Color(theme.palette.canvas))
        .palSafeAreaBar(edge: .bottom) {
            FloatingSearchLauncher(
                accessibilityLabel: String(localized: "Search"),
                accessibilityIdentifier: "rosterSearchField",
                leadingButton: router.capabilities.contains(.connectApps)
                    ? FloatingSearchBarLeadingButton(
                        systemName: "square.grid.2x2",
                        accessibilityLabel: String(localized: "Connect apps"),
                        accessibilityIdentifier: "connectAppsButton"
                    ) { router.presentConnectApps() }
                    : nil
            ) { router.openSearch() }
        }
        .onChange(of: scenePhase) { _, phase in
            if phase == .active { roster.nudge() }
        }
        .overlay {
            if roster.isLoaded, roster.bots.isEmpty {
                ContentUnavailableView {
                    Label("No bots yet", palIcon: "face.smiling")
                } description: { Text("Bots you create appear here.") }
            }
        }
        .botManagementDialogs(roster: roster, router: router)
    }
}

private struct HomeBotLink: View {
    let bot: BotRow
    let roster: RosterModel
    let router: AppRouter
    var dense = false

    var body: some View {
        RouteLink(
            value: AppRoute.chat(botName: bot.name),
            isSelected: router.path.first == .chat(botName: bot.name),
            select: { router.openChat(botName: bot.name) }
        ) {
            HomeRow(bot: bot, activity: roster.activity(for: bot.name), mood: roster.avatarMood(for: bot.name), dense: dense)
                .botContextMenu(bot, roster: roster, router: router)
        }
        .buttonStyle(HomeRowButtonStyle(radius: 10))
        .accessibilityIdentifier("botRow-\(bot.name)")
        .accessibilityValue(Text(roster.activity(for: bot.name).accessibilityValue))
    }
}

struct HomeRowButtonStyle: ButtonStyle { // glass-lint: ok
    let radius: CGFloat

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .background(
                configuration.isPressed ? PalTokens.selected : Color.clear,
                in: RoundedRectangle(cornerRadius: radius, style: .continuous)
            )
            .contentShape(RoundedRectangle(cornerRadius: radius, style: .continuous))
    }
}

private struct HiddenBotsSection: View {
    let roster: RosterModel
    let router: AppRouter

    @AppStorage("home.hiddenExpanded") private var expanded = false

    var body: some View {
        VStack(spacing: 0) {
            Button { withAnimation(.snappy(duration: 0.18)) { expanded.toggle() } } label: {
                HStack(spacing: 6) {
                    Text("Hidden Bots")
                        .font(.ramp(iOS: .footnote, mac: .body))
                        .foregroundStyle(PalTokens.textTertiary)
                    Spacer(minLength: 0)
                    Text("\(roster.hiddenBots.count)")
                        .font(.ramp(iOS: .footnote, mac: .body))
                        .foregroundStyle(PalTokens.textTertiary)
                    PalIcon("chevron.right", ink: .tertiary)
                        .font(.ramp(iOS: .caption2, mac: .caption, weight: .semibold))
                        .rotationEffect(.degrees(expanded ? 90 : 0))
                }
                .padding(.horizontal, PalMetrics.homeRowInset - 8)
                .frame(minHeight: 44)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel(Text("Hidden Bots"))
            .accessibilityValue(Text("\(roster.hiddenBots.count)"))
            .accessibilityHint(Text(expanded ? "Collapses the hidden bots" : "Shows the hidden bots"))
            .accessibilityIdentifier("hiddenBotsHeader")
            if expanded {
                VStack(spacing: 0) {
                    ForEach(roster.hiddenBots) { bot in
                        HomeBotLink(bot: bot, roster: roster, router: router)
                    }
                }
                .accessibilityElement(children: .contain)
                .accessibilityIdentifier("hiddenBotsList")
                .transition(.opacity)
            }
        }
        .padding(.top, 6)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("hiddenBots")
    }
}

enum AdminErrorCopy {
    static func message(_ error: BotAdminError?) -> String {
        switch error {
        case .permissionDenied: String(localized: "This device isn't allowed to change bots.")
        case .botNotFound: String(localized: "That bot no longer exists.")
        case .conflict: String(localized: "Another device changed this bot at the same time. Try again.")
        case .invalidName: String(localized: "Choose a name between 1 and 60 characters.")
        default: String(localized: "Try again in a moment.")
        }
    }
}

private struct PinnedHero: View {
    let roster: RosterModel
    let router: AppRouter

    var body: some View {
        ViewThatFits(in: .horizontal) {
            cells.frame(maxWidth: .infinity)
            ScrollView(.horizontal, showsIndicators: false) {
                cells.padding(.horizontal, 8)
            }
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("pinnedHero")
    }

    private var cells: some View {
        HStack(alignment: .top, spacing: 12) {
            ForEach(roster.pinned) { bot in
                RouteLink(
                    value: AppRoute.chat(botName: bot.name),
                    isSelected: router.path.first == .chat(botName: bot.name),
                    select: { router.openChat(botName: bot.name) }
                ) {
                    HeroCell(bot: bot, activity: roster.activity(for: bot.name), mood: roster.avatarMood(for: bot.name))
                        .botContextMenu(bot, roster: roster, router: router)
                }
                .buttonStyle(HomeRowButtonStyle(radius: 12))
                .accessibilityIdentifier("botRow-\(bot.name)")
                .accessibilityValue(Text(roster.activity(for: bot.name).accessibilityValue))
            }
        }
    }
}

private struct HeroCell: View {
    let bot: BotRow
    let activity: BotActivity
    let mood: AvatarMood

    @Environment(\.hermesTheme) private var theme
    @Environment(\.dynamicTypeSize) private var typeSize

    private var heroLabel: String {
        let base = bot.isPrimary ? "\(bot.displayName), primary bot" : "\(bot.displayName), pinned"
        return bot.isUnread ? "\(base), unread" : base
    }

    var body: some View {
        VStack(spacing: PalMetrics.heroNameGap) {
            AvatarBadge(
                diameter: PalMetrics.heroDiameter,
                showsPrimaryBadge: bot.isPrimary,
                accessibilityIdentifier: "heroAvatar-\(bot.name)"
            ) {
                BotAvatarView(spec: bot.spec, size: PalMetrics.heroAvatarFrame, mood: mood) // perf-lint: ok hero avatar animates freely
                    .opacity(activity.avatarOpacity)
            }
            .frame(width: PalMetrics.heroDiameter, height: PalMetrics.heroDiameter)
            Text(bot.displayName)
                .hermesText(.heroName)
                .foregroundStyle(PalTokens.textPrimary.opacity(0.9))
                .lineLimit(typeSize.isAccessibilitySize ? 3 : 1)
                .multilineTextAlignment(.center)
        }
        .padding(.vertical, 8)
        .frame(minWidth: 112, maxWidth: typeSize.isAccessibilitySize ? 260 : 112)
        .overlay(alignment: .topTrailing) {
            if bot.isUnread {
                Circle()
                    .fill(Color(theme.palette.accentBlue))
                    .frame(width: 10, height: 10)
                    .padding(8)
                    .accessibilityHidden(true)
            }
        }
        .contentShape(RoundedRectangle(cornerRadius: 12, style: .continuous))
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(Text(heroLabel))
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
    private var rowLayout: AnyLayout {
        stacks ? AnyLayout(VStackLayout(alignment: .leading, spacing: 8)) : AnyLayout(HStackLayout(spacing: 12))
    }
    private var headerLayout: AnyLayout {
        stacks ? AnyLayout(VStackLayout(alignment: .leading, spacing: 4)) : AnyLayout(HStackLayout(alignment: .firstTextBaseline))
    }

    var body: some View {
        rowLayout {
            BotRowAvatar(bot: bot, activity: activity, mood: mood, dense: dense)
            VStack(alignment: .leading, spacing: PalMetrics.homeRowTextGap) {
                headerLayout {
                    Text(bot.displayName)
                        .hermesText(.botName)
                        .foregroundStyle(PalTokens.textPrimary)
                        .lineLimit(stacks ? nil : 1)
                        .fixedSize(horizontal: false, vertical: stacks)
                    if !stacks { Spacer(minLength: 8) }
                    if let lastActive = bot.lastActive {
                        Text(RosterTimestamp.label(for: lastActive))
                            .hermesText(.timestamp)
                            .foregroundStyle(PalTokens.textTertiary)
                    }
                    if bot.isUnread {
                        Circle()
                            .fill(Color(theme.palette.accentBlue))
                            .frame(width: 9, height: 9)
                            .accessibilityHidden(true)
                    }
                }
                if PreviewLine.hasContent(bot: bot, activity: activity) {
                    PreviewLine(bot: bot, activity: activity, lineLimit: stacks ? 3 : 2)
                }
            }
        }
        .padding(.horizontal, PalMetrics.homeRowInset - 8)
        .padding(.vertical, stacks ? 12 : 8)
        .frame(maxWidth: .infinity, minHeight: dense ? PalMetrics.denseHomeRowPitch : PalMetrics.homeRowPitch, alignment: .leading)
        .contentShape(Rectangle())
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(Text(accessibilityText))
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

    private var glyph: (name: String, color: Color, label: LocalizedStringKey)? {
        if let glyph = activity.glyph { return (glyph.systemName, glyph.color, glyph.label) }
        if case .fromBot = bot.preview.kind { return ("person.bubble", Color(theme.palette.textSecondary), "Message from another bot") }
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
    }
}
