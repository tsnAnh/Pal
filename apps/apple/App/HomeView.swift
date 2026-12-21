import PalBotProfile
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
    @State private var confirmation: AccountConfirmation?

    private var shownRooms: [Room] { rooms.isAvailable ? rooms.rooms : [] }

    var body: some View {
        ScrollView {
            LazyVStack(spacing: 0) {
                content(roster.homeContent(roomCount: shownRooms.count))
            }
            .padding(.bottom, 24)
        }
        .palSoftScrollEdge(for: .top)
        .movesUpdatedBotsToTop(in: roster)
        .accessibilityIdentifier("rosterScreen")
        .toolbar {
            ToolbarItem(placement: .leadingBar) {
                HomeAccountButton(
                    entries: HomeAccountEntry.entries(for: router.capabilities),
                    usageValue: hub.usageHeadline,
                    initial: hub.owner.initial(fallback: connection.userInitial),
                    photo: hub.owner.photo,
                    link: roster.link,
                    open: open
                )
            }
            if rooms.canCreate {
                ToolbarItem(placement: .trailingBar) {
                    Button { rooms.showsCreate = true } label: {
                        PalIcon("person.2")
                    }
                    .accessibilityLabel(Text("New Group Chat"))
                    .accessibilityIdentifier("createRoomButton")
                }
                #if os(iOS)
                PalToolbarSpacer(placement: .trailingBar)
                #endif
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
                trailingButton: router.capabilities.contains(.connectApps)
                    ? FloatingSearchBarButton(
                        systemName: "square.grid.2x2",
                        accessibilityLabel: String(localized: "Apps"),
                        accessibilityIdentifier: "connectAppsButton"
                    ) { router.openApps() }
                    : nil
            ) { router.openSearch() }
        }
        .onChange(of: scenePhase) { _, phase in
            if phase == .active { roster.nudge() }
        }
        .task(id: scenePhase) {
            if scenePhase == .active { await hub.refreshUsageIfStale() }
        }
        .macAlert(item: $confirmation) { $0.dialog(for: connection) }
        .botManagementDialogs(roster: roster, router: router)
    }

    @ViewBuilder
    private func content(_ state: HomeContent) -> some View {
        switch state {
        case .loading:
            DelayedReveal(after: ChatLoading.delay) { HomeLoadingSkeleton() }
        case .unreachable:
            HomeOfflineCard(hasContent: false)
                .padding(.top, PalMetrics.heroTopPadding)
        case .empty(let heroBots):
            hero(heroBots)
            HomeEmptyBlock(hero: heroBots) { router.present(.createBot) }
        case .roster(let heroBots, let offline):
            hero(heroBots)
            if offline { HomeOfflineCard(hasContent: true) }
            list
        }
    }

    @ViewBuilder
    private func hero(_ bots: [BotRow]) -> some View {
        if !bots.isEmpty {
            PinnedHero(bots: bots, roster: roster, router: router)
                .padding(.top, PalMetrics.heroTopPadding)
                .padding(.bottom, PalMetrics.heroRowSpacing)
        }
    }

    @ViewBuilder
    private var list: some View {
        let leads = roster.homeRunLeads
        SidebarRows(roster: roster, metrics: .phone, rowSpacing: 0, flat: roster.rows) { bot, dense in
            HomeBotLink(bot: bot, roster: roster, router: router, dense: dense, showsDivider: !leads.contains(bot.name))
        }
        if !shownRooms.isEmpty {
            RoomsHomeSection(rooms: rooms, roster: roster, router: router, leadsList: roster.rows.isEmpty)
        }
        if !roster.hiddenBots.isEmpty {
            HiddenBotsSection(roster: roster, router: router)
        }
    }

    private func open(_ entry: HomeAccountEntry) {
        switch entry {
        case .usage: router.presentSettings(destination: .usage)
        case .settings: router.present(.settings)
        case .kanban: router.presentKanban()
        case .addAccount: confirmation = .addAccount
        case .logOut: confirmation = .signOut
        }
    }
}

enum HomeAccountEntry: CaseIterable, Identifiable {
    case usage
    case settings
    case kanban
    case addAccount
    case logOut

    var id: Self { self }

    static func entries(for capabilities: Set<AppCapability>) -> [HomeAccountEntry] {
        allCases.filter { $0.isOffered(by: capabilities) }
    }

    private func isOffered(by capabilities: Set<AppCapability>) -> Bool {
        switch self {
        case .usage, .settings, .addAccount, .logOut: true
        case .kanban: capabilities.contains(.kanban)
        }
    }

    var startsSessionGroup: Bool { self == .addAccount }

    var title: LocalizedStringKey {
        switch self {
        case .usage: "Usage"
        case .settings: "Settings"
        case .kanban: "Pal Kanban"
        case .addAccount: "Add account"
        case .logOut: "Log out"
        }
    }

    var symbol: String {
        switch self {
        case .usage: "chart.bar"
        case .settings: "gearshape"
        case .kanban: "rectangle.split.3x1"
        case .addAccount: "person.badge.plus"
        case .logOut: "rectangle.portrait.and.arrow.right"
        }
    }

    var accessibilityIdentifier: String {
        switch self {
        case .usage: "accountMenuUsage"
        case .settings: "accountMenuSettings"
        case .kanban: "kanbanButton"
        case .addAccount: "accountMenuAdd"
        case .logOut: "accountMenuLogout"
        }
    }
}

private struct HomeAccountButton: View {
    let entries: [HomeAccountEntry]
    let usageValue: String?
    let initial: String
    let photo: CGImage?
    let link: GatewayLink
    let open: (HomeAccountEntry) -> Void

    var body: some View {
        Menu {
            ForEach(entries) { entry in
                if entry.startsSessionGroup { Divider() }
                Button { open(entry) } label: {
                    Label(entry.title, palIcon: entry.symbol)
                    if entry == .usage, let usageValue { Text(usageValue) }
                }
                .accessibilityIdentifier(entry.accessibilityIdentifier)
            }
        } label: {
            UserAvatarView(initial: initial, photo: photo, link: link)
        }
        .accessibilityLabel(Text("Account and settings"))
        .accessibilityIdentifier("userAvatarButton")
    }
}

private struct HomeBotLink: View {
    let bot: BotRow
    let roster: RosterModel
    let router: AppRouter
    var dense = false
    var showsDivider = true

    var body: some View {
        RouteLink(
            value: AppRoute.chat(botName: bot.name),
            isSelected: router.path.first == .chat(botName: bot.name),
            select: { router.openChat(botName: bot.name) }
        ) {
            HomeRow(bot: bot, activity: roster.activity(for: bot.name), mood: roster.avatarMood(for: bot.name), dense: dense)
                .botContextMenu(bot, roster: roster, router: router)
        }
        .buttonStyle(HomeRowButtonStyle())
        .zoomSource(.chat(botName: bot.name))
        .homeRowDivider(showsDivider)
        .accessibilityIdentifier("botRow-\(bot.name)")
        .accessibilityValue(Text(roster.activity(for: bot.name).accessibilityValue))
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
                .padding(.horizontal, PalMetrics.homeRowInset)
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
                        HomeBotLink(bot: bot, roster: roster, router: router, showsDivider: bot.id != roster.hiddenBots.first?.id)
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
    let bots: [BotRow]
    let roster: RosterModel
    let router: AppRouter

    var body: some View {
        ViewThatFits(in: .horizontal) {
            cells.frame(maxWidth: .infinity)
            ScrollView(.horizontal, showsIndicators: false) {
                cells.padding(.horizontal, PalMetrics.screenMargin)
            }
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("pinnedHero")
    }

    private var cells: some View {
        HStack(alignment: .top, spacing: PalMetrics.heroSpacing) {
            ForEach(bots) { bot in
                RouteLink(
                    value: AppRoute.chat(botName: bot.name),
                    isSelected: router.path.first == .chat(botName: bot.name),
                    select: { router.openChat(botName: bot.name) }
                ) {
                    HeroCell(bot: bot, activity: roster.activity(for: bot.name), mood: roster.avatarMood(for: bot.name))
                        .botContextMenu(bot, roster: roster, router: router)
                }
                .buttonStyle(HomeRowButtonStyle(radius: PalMetrics.cardRadius))
                .zoomSource(.chat(botName: bot.name))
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

    private var stacks: Bool { typeSize.isAccessibilitySize }

    var body: some View {
        VStack(alignment: stacks ? .leading : .center, spacing: PalMetrics.heroNameGap) {
            AvatarBadge(
                diameter: PalMetrics.heroDiameter,
                showsPrimaryBadge: bot.isPrimary,
                accessibilityIdentifier: "heroAvatar-\(bot.name)"
            ) {
                BotAvatarView(spec: bot.spec, size: PalMetrics.heroAvatarFrame, mood: mood) // perf-lint: ok hero avatar animates freely
                    .opacity(activity.avatarOpacity)
            }
            .frame(width: PalMetrics.heroDiameter, height: PalMetrics.heroDiameter)
            .overlay(alignment: .topTrailing) {
                if bot.isUnread {
                    Circle()
                        .fill(Color(theme.palette.accentBlue))
                        .frame(width: PalMetrics.unreadDotDiameter + 2, height: PalMetrics.unreadDotDiameter + 2)
                        .accessibilityHidden(true)
                }
            }
            Text(bot.displayName)
                .hermesText(.heroName)
                .foregroundStyle(PalTokens.textPrimary)
                .lineLimit(stacks ? 3 : 1)
                .multilineTextAlignment(stacks ? .leading : .center)
                .fixedSize(horizontal: false, vertical: stacks)
        }
        .padding(.vertical, 4)
        .frame(width: stacks ? nil : PalMetrics.heroCellWidth, alignment: stacks ? .leading : .center)
        .frame(maxWidth: stacks ? PalMetrics.heroAccessibilityCellWidth : nil, alignment: .leading)
        .contentShape(RoundedRectangle(cornerRadius: PalMetrics.cardRadius, style: .continuous))
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(Text(heroLabel))
    }
}
