#if os(macOS)
import PalBotProfile
import PalDesign
import PalDiagnostics
import PalRoster
import SwiftUI

struct MacSidebar: View {
    @Bindable var roster: RosterModel
    let connection: ConnectionModel
    let router: AppRouter

    @Environment(MacShell.self) private var shell
    @Environment(RoomsModel.self) private var rooms

    private var availableRooms: [Room] { rooms.isAvailable ? rooms.rooms : [] }

    private func content(hero: [BotRow]) -> HomeContent {
        HomeRosterFacts(
            pinned: hero,
            listed: Array(MacShell.ordered(roster).dropFirst(hero.count)),
            hasHidden: !roster.hiddenBots.isEmpty,
            hasRooms: !availableRooms.isEmpty,
            isLoaded: roster.isLoaded,
            link: roster.link
        ).content
    }

    var body: some View {
        let hero = MacShell.hero(in: roster)
        let state = content(hero: hero)
        VStack(spacing: 0) {
            topBar
            heroSection(hero, state: state)
            MacSidebarSearchButton { router.openSearch() }
                .padding(.horizontal, 12)
                .padding(.bottom, 8)
            ScrollView {
                LazyVStack(spacing: 0) {
                    stateContent(state, hero: hero)
                }
                .boundedToColumn()
                .padding(.horizontal, 8)
                .padding(.bottom, 8)
            }
            .scrollIndicators(.never)
            .movesUpdatedBotsToTop(in: roster)
            .accessibilityIdentifier("rosterScreen")
            MacSidebarFooter(connection: connection, roster: roster, router: router)
        }
        .background(PalTokens.sidebar)
        .overlay(alignment: .trailing) { PalHairline(axis: .vertical) }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("sidebarExpanded")
    }

    @ViewBuilder
    private func heroSection(_ hero: [BotRow], state: HomeContent) -> some View {
        if case .loading = state {
            DelayedReveal(after: ChatLoading.delay) { HomeSkeletonHero(layout: .mac) }
                .padding(.top, 4)
                .padding(.bottom, 12)
        } else if !hero.isEmpty {
            MacHeroGrid(bots: hero, roster: roster, router: router)
                .padding(.top, 4)
                .padding(.horizontal, 12)
                .padding(.bottom, 12)
        }
    }

    @ViewBuilder
    private func stateContent(_ state: HomeContent, hero: [BotRow]) -> some View {
        switch state {
        case .loading:
            DelayedReveal(after: ChatLoading.delay) { HomeSkeletonRows(layout: .mac) }
        case .unreachable:
            HomeOfflineCard(hasContent: false, layout: .mac)
        case .empty(let heroBots):
            HomeEmptyBlock(hero: heroBots) { router.present(.createBot) }
        case .roster(_, let offline):
            if offline { HomeOfflineCard(hasContent: true, layout: .mac) }
            list(hero: hero)
        }
    }

    @ViewBuilder
    private func list(hero: [BotRow]) -> some View {
        SidebarRows(roster: roster, metrics: .mac, rowSpacing: 0, flat: Array(MacShell.ordered(roster).dropFirst(hero.count))) { bot, _ in
            MacBotRow(bot: bot, roster: roster, router: router)
        }
        if !availableRooms.isEmpty {
            MacRoomRows(rooms: rooms, roster: roster, router: router)
        }
        if !roster.hiddenBots.isEmpty {
            MacHiddenBots(roster: roster, router: router)
                .padding(.top, 6)
        }
    }

    private var topBar: some View {
        HStack(spacing: 4) {
            Color.clear.frame(width: MacMetrics.trafficLightCenter.x + 2 * MacMetrics.trafficLightPitch)
            Spacer(minLength: 0)
            if rooms.canCreate {
                MacToolbarButton(systemName: "person.2", label: String(localized: "New Group Chat"), identifier: "createRoomButton") {
                    rooms.showsCreate = true
                }
            }
            MacToolbarButton(systemName: "plus", label: String(localized: "Create New Bot"), identifier: "createBotButton") { router.present(.createBot) }
            MacToolbarButton(systemName: "sidebar.left", label: String(localized: "Hide Sidebar"), identifier: "sidebarToggle") { shell.toggleSidebar() }
        }
        .padding(.trailing, 12)
        .frame(height: MacMetrics.topBarHeight)
    }
}

extension HomeStateLayout {
    static let mac = HomeStateLayout(
        heroDiameter: MacMetrics.heroAvatar,
        heroCellWidth: MacMetrics.heroTileWidth,
        heroSpacing: 12,
        heroNameGap: 4,
        heroNameBar: CGSize(width: 36, height: 9),
        heroTopPadding: 4,
        heroBottomPadding: 12,
        rowAvatar: MacMetrics.rowAvatar,
        rowGap: MacMetrics.rowSpacing,
        rowInset: MacMetrics.rowInset,
        rowVerticalPadding: (MacMetrics.rowHeight - MacMetrics.rowAvatar) / 2,
        rowTitleBar: nil,
        rowLineHeight: 10,
        rowLineFractions: [0.70, 0.58, 0.64, 0.46],
        captionTopPadding: 14,
        cardMargin: 0
    )
}

struct MacToolbarButton<Glyph: View>: View {
    let label: String
    let identifier: String
    var isOn = false
    let action: () -> Void
    @ViewBuilder let glyph: (PalIconInk) -> Glyph

    @State private var hovering = false

    var body: some View {
        Button(action: action) {
            glyph(isOn ? .primary : .secondary)
                .frame(width: MacMetrics.toolbarButton, height: MacMetrics.toolbarButton)
                .background(isOn ? PalTokens.selected : hovering ? PalTokens.hover : Color.clear, in: RoundedRectangle(cornerRadius: 8, style: .continuous))
                .contentShape(RoundedRectangle(cornerRadius: 8, style: .continuous))
        }
        .buttonStyle(.plain)
        .onHover { hovering = $0 }
        .help(label)
        .accessibilityLabel(Text(label))
        .accessibilityAddTraits(isOn ? .isSelected : [])
        .accessibilityIdentifier(identifier)
    }
}

extension MacToolbarButton where Glyph == PalToolbarGlyph {
    init(systemName: String, label: String, identifier: String, isOn: Bool = false, action: @escaping () -> Void) {
        self.init(label: label, identifier: identifier, isOn: isOn, action: action) { PalToolbarGlyph(systemName: systemName, ink: $0) }
    }
}

struct PalToolbarGlyph: View {
    let systemName: String
    let ink: PalIconInk

    var body: some View {
        PalIcon(systemName, ink: ink).font(.body)
    }
}

struct MacWindowControls: View {
    @Environment(MacShell.self) private var shell

    var body: some View {
        HStack(spacing: 0) {
            Color.clear.frame(width: MacMetrics.trafficLightCenter.x + 2 * MacMetrics.trafficLightPitch + 14)
            MacToolbarButton(systemName: "sidebar.left", label: String(localized: "Show Sidebar"), identifier: "sidebarToggle") { shell.toggleSidebar() }
        }
        .frame(height: MacMetrics.topBarHeight)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("sidebarCollapsed")
    }
}

private struct MacSidebarSearchButton: View {
    let action: () -> Void

    @State private var hovering = false

    var body: some View {
        Button(action: action) {
            HStack(spacing: 8) {
                PalIcon("magnifyingglass", ink: .tertiary)
                    .font(.callout)
                Text("Search")
                    .hermesText(.searchPrompt)
                    .foregroundStyle(PalTokens.textTertiary)
                Spacer(minLength: 0)
            }
            .padding(.horizontal, 8)
            .frame(height: 28)
            .background(hovering ? PalTokens.selected : PalTokens.hover, in: RoundedRectangle(cornerRadius: 8, style: .continuous))
            .contentShape(RoundedRectangle(cornerRadius: 8, style: .continuous))
        }
        .buttonStyle(.plain)
        .onHover { hovering = $0 }
        .help(String(localized: "Search"))
        .accessibilityLabel(Text("Search"))
        .accessibilityIdentifier("rosterSearchField")
    }
}

struct MacIconButton: View {
    let systemName: String
    let label: String
    let identifier: String
    var diameter: CGFloat = 33
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            PalIcon(systemName, ink: .secondary)
                .font(.title3)
                .frame(width: diameter, height: diameter)
                .palGlass(Circle())
                .contentShape(Circle())
        }
        .buttonStyle(.plain)
        .help(label)
        .accessibilityLabel(Text(label))
        .accessibilityIdentifier(identifier)
    }
}

struct MacConnectAppsGlyph: View {
    var size: CGFloat = 16
    var ink: PalIconInk = .secondary

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        let cell = size * 0.4
        let gap = size * 0.2
        ZStack(alignment: .topLeading) {
            ForEach(0..<3, id: \.self) { index in
                RoundedRectangle(cornerRadius: size * 0.1, style: .continuous)
                    .strokeBorder(lineWidth: size * 0.1)
                    .frame(width: cell, height: cell)
                    .offset(x: CGFloat(index % 2) * (cell + gap), y: CGFloat(index / 2) * (cell + gap))
            }
            PalIcon("plus", ink: ink)
                .font(.system(size: size * 0.5, weight: .semibold))
                .frame(width: cell, height: cell)
                .offset(x: cell + gap, y: cell + gap)
        }
        .frame(width: size, height: size, alignment: .topLeading)
        .foregroundStyle(Color(ink.resolvedRGB(in: theme.palette) ?? theme.palette.textSecondary))
        .accessibilityHidden(true)
    }
}

private struct MacBotRow: View {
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
            HStack(spacing: MacMetrics.rowSpacing) {
                MacBotAvatar(bot: bot, roster: roster, diameter: MacMetrics.rowAvatar)
                Text(bot.displayName)
                    .hermesText(.botName)
                    .foregroundStyle(PalTokens.textPrimary)
                    .lineLimit(1)
                    .layoutPriority(1)
                if isSelected, PreviewLine.hasContent(bot: bot, activity: activity) {
                    PreviewLine(bot: bot, activity: activity)
                        .frame(maxWidth: .infinity, alignment: .leading)
                } else {
                    Spacer(minLength: 0)
                }
                if !isSelected { MacUnreadDot(bot: bot) }
            }
            .padding(.horizontal, MacMetrics.rowInset)
            .frame(height: MacMetrics.rowHeight)
            .background(
                isSelected ? PalTokens.selected : hovering ? PalTokens.hover : Color.clear,
                in: RoundedRectangle(cornerRadius: 8, style: .continuous)
            )
            .contentShape(RoundedRectangle(cornerRadius: 8, style: .continuous))
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(Text(MacBotAccessibility.label(bot)))
        }
        .buttonStyle(.plain)
        .boundedToColumn()
        .onHover { hovering = $0 }
        .botContextMenu(bot, roster: roster, router: router)
        .accessibilityIdentifier("botRow-\(bot.name)")
        .accessibilityValue(Text(activity.accessibilityValue))
    }
}

struct MacUnreadDot: View {
    let bot: BotRow

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        if bot.isUnread {
            Circle()
                .fill(Color(theme.palette.accentBlue))
                .frame(width: 8, height: 8)
                .accessibilityHidden(true)
        }
    }
}

private struct MacHiddenBots: View {
    let roster: RosterModel
    let router: AppRouter

    @AppStorage("mac.sidebar.hiddenExpanded") private var expanded = false
    @State private var hovering = false

    var body: some View {
        VStack(spacing: 3) {
            Button { withAnimation(.snappy(duration: 0.18)) { expanded.toggle() } } label: {
                HStack(spacing: 6) {
                    Text("Hidden Bots")
                        .font(.subheadline)
                        .foregroundStyle(PalTokens.textTertiary)
                    Spacer(minLength: 0)
                    Text("\(roster.hiddenBots.count)")
                        .font(.subheadline)
                        .foregroundStyle(PalTokens.textTertiary)
                    PalIcon("chevron.right", ink: .tertiary)
                        .font(.caption.weight(.semibold))
                        .imageScale(.small)
                        .rotationEffect(.degrees(expanded ? 90 : 0))
                        .opacity(hovering || expanded ? 1 : 0)
                }
                .padding(.horizontal, 10)
                .frame(minHeight: 28)
                .background(hovering ? PalTokens.hover : Color.clear, in: RoundedRectangle(cornerRadius: 8, style: .continuous))
                .contentShape(RoundedRectangle(cornerRadius: 8, style: .continuous))
            }
            .buttonStyle(.plain)
            .onHover { hovering = $0 }
            .accessibilityLabel(Text("Hidden Bots"))
            .accessibilityValue(Text("\(roster.hiddenBots.count)"))
            .accessibilityHint(Text(expanded ? "Collapses the hidden bots" : "Shows the hidden bots"))
            .accessibilityIdentifier("hiddenBotsHeader")
            if expanded {
                VStack(spacing: 3) {
                    ForEach(roster.hiddenBots) { bot in
                        MacBotRow(bot: bot, roster: roster, router: router)
                    }
                }
                .accessibilityElement(children: .contain)
                .accessibilityIdentifier("hiddenBotsList")
                .transition(.opacity)
            }
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("hiddenBots")
    }
}

struct MacBotAvatar: View {
    let bot: BotRow
    let roster: RosterModel
    let diameter: CGFloat
    var showsPrimaryBadge = false

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        let activity = roster.activity(for: bot.name)
        AvatarBadge(diameter: diameter, showsPrimaryBadge: showsPrimaryBadge && bot.isPrimary, accessibilityIdentifier: "rowAvatar-\(bot.name)") {
            BotAvatarView(spec: bot.spec, size: diameter * 1.2, mood: roster.avatarMood(for: bot.name), sharesSlot: true)
                .opacity(activity.avatarOpacity)
        }
        .frame(width: diameter, height: diameter)
        .overlay(alignment: showsPrimaryBadge && bot.isPrimary ? .topTrailing : .bottomTrailing) {
            if activity == .working {
                Circle()
                    .fill(Color(theme.palette.workingDot))
                    .frame(width: 9, height: 9)
                    .accessibilityHidden(true)
            }
        }
    }
}

enum MacBotAccessibility {
    static func label(_ bot: BotRow) -> String {
        var parts = [bot.displayName]
        if bot.isUnread { parts.append(String(localized: "unread")) }
        if bot.isPrimary { parts.append(String(localized: "primary bot")) }
        if !bot.preview.text.isEmpty { parts.append(bot.preview.text) }
        if let lastActive = bot.lastActive { parts.append(RosterTimestamp.label(for: lastActive)) }
        return parts.joined(separator: ", ")
    }
}

struct MacAccountAvatar: View {
    let connection: ConnectionModel
    let roster: RosterModel
    var diameter: CGFloat = 33

    @Environment(\.hermesTheme) private var theme
    @Environment(SettingsHub.self) private var hub

    private var presenceLabel: LocalizedStringKey {
        switch roster.link {
        case .connected: "Connected"
        case .reconnecting: "Reconnecting"
        case .offline: "Offline"
        }
    }

    private var alertColor: Color? {
        switch roster.link {
        case .connected: nil
        case .reconnecting: .orange
        case .offline: Color(theme.palette.textTertiary)
        }
    }

    var body: some View {
        face
            .frame(width: diameter, height: diameter)
            .background(PalTokens.control, in: Circle())
            .clipShape(Circle())
            .overlay(alignment: .bottomTrailing) {
                if let alertColor {
                    Circle()
                        .fill(alertColor)
                        .frame(width: 9, height: 9)
                        .overlay(Circle().stroke(PalTokens.sidebar, lineWidth: 1.5))
                }
            }
            .accessibilityElement(children: .ignore)
            .accessibilityValue(Text(presenceLabel))
    }

    @ViewBuilder
    private var face: some View {
        if let photo = hub.owner.photo {
            Image(decorative: photo, scale: 1)
                .resizable()
                .scaledToFill()
        } else {
            Text(hub.owner.initial(fallback: connection.userInitial))
                .font(.system(size: diameter * 0.42, weight: .semibold))
                .foregroundStyle(PalTokens.textPrimary)
        }
    }
}

private struct MacSidebarFooter: View {
    let connection: ConnectionModel
    let roster: RosterModel
    let router: AppRouter

    @Environment(MacShell.self) private var shell

    var body: some View {
        HStack(spacing: 4) {
            Button { shell.showsAccountMenu.toggle() } label: {
                HStack(spacing: 8) {
                    MacAccountAvatar(connection: connection, roster: roster, diameter: 24)
                    Text(connection.userName.isEmpty ? String(localized: "Account") : connection.userName)
                        .hermesText(.rowTitle)
                        .foregroundStyle(PalTokens.textPrimary)
                        .lineLimit(1)
                    Spacer(minLength: 0)
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel(Text("Account and settings"))
            .accessibilityIdentifier("userAvatarButton")
            if router.capabilities.contains(.connectApps) {
                MacToolbarButton(label: String(localized: "Apps"), identifier: "connectAppsButton") {
                    router.openApps()
                } glyph: { ink in
                    MacConnectAppsGlyph(size: 14, ink: ink)
                }
            }
            if router.capabilities.contains(.kanban) {
                MacToolbarButton(
                    systemName: "rectangle.split.3x1", label: String(localized: "Pal Kanban"), identifier: "kanbanButton",
                    isOn: router.path.first == .kanban
                ) { router.presentKanban() }
            }
            MacToolbarButton(systemName: "gearshape", label: String(localized: "Settings"), identifier: "sidebarSettingsButton") {
                router.present(.settings)
            }
        }
        .padding(.leading, 16)
        .padding(.trailing, 12)
        .frame(height: MacMetrics.footerHeight)
        .background(PalTokens.sidebar)
        .overlay(alignment: .top) { PalHairline() }
    }
}

#endif
