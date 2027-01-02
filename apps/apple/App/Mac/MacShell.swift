#if os(macOS)
import AppKit
import PalDesign
import PalDiagnostics
import SwiftUI

@MainActor
@Observable
final class MacShell {
    static let sidebarHiddenKey = "mac.sidebar.hidden"
    static let detailsKey = "mac.details.pane"

    private(set) var layout: MacShellLayoutState
    var windowWidth = MacLayoutMetrics.defaultWindowWidth
    var showsShortcuts = false
    var showsAccountMenu = false
    var messageMenu: MacMessageMenuRequest?
    var attachMenu: MacAttachMenuRequest?
    var chatMenu: MacChatMenuRequest?
    var settingsPage = SettingsDestination.general
    var appsRequest = AppsRequest()
    var pendingImportMemory = false
    private(set) var composerFocusToken = 0
    private(set) var findToken = 0

    @ObservationIgnored let sidebarWidth: DragWidth
    @ObservationIgnored private let defaults: UserDefaults

    init(defaults: UserDefaults = .standard) {
        self.defaults = defaults
        sidebarWidth = .sidebar(defaults: defaults)
        layout = MacShellLayoutState(
            sidebarShown: !defaults.bool(forKey: Self.sidebarHiddenKey),
            details: defaults.string(forKey: Self.detailsKey).flatMap(MacDetailsPane.init(rawValue:)) ?? .hidden
        )
    }

    func followSettingsRequest(of router: AppRouter) {
        guard let destination = router.settingsDestination else { return }
        openSettings(destination)
        if destination == .apps { appsRequest = router.appsRequest }
    }

    func openSettings(_ destination: SettingsDestination) {
        settingsPage = destination.macPage
        if destination == .importMemory { pendingImportMemory = true }
    }

    func allocation(fullWindow: Bool, detailsAvailable: Bool) -> MacShellAllocation {
        var state = layout
        if !detailsAvailable { state.details = .hidden }
        return state.allocate(window: windowWidth, sidebarWidth: CGFloat(sidebarWidth.live), fullWindow: fullWindow)
    }

    private var current: MacShellAllocation {
        allocation(fullWindow: false, detailsAvailable: true)
    }

    var showsDetails: Bool {
        current.detailsPlacement != .hidden
    }

    func toggleSidebar() {
        withAnimation(MacMotion.systemPane) {
            switch current.sidebar {
            case .docked: layout.sidebarShown = false
            case .overlay: layout.floating = nil
            case .hidden:
                layout.sidebarShown = true
                if !MacLayoutMetrics.sidebarDocks(window: windowWidth, sidebarWidth: CGFloat(sidebarWidth.live)) {
                    layout.floating = .sidebar
                }
            }
        }
        defaults.set(!layout.sidebarShown, forKey: Self.sidebarHiddenKey)
    }

    func closeSidebarOverlay() {
        guard layout.floating == .sidebar else { return }
        withAnimation(MacMotion.systemPane) { layout.floating = nil }
    }

    func closeOverlay() {
        switch layout.floating {
        case .sidebar: closeSidebarOverlay()
        case .details: hideDetails()
        case nil: break
        }
    }

    func toggleDetails() {
        if showsDetails { hideDetails() } else { present(.inspector) }
    }

    func showDetails() {
        present(.inspector)
    }

    func hideDetails() {
        withAnimation(MacMotion.systemPane) {
            layout.details = .hidden
            if layout.floating == .details { layout.floating = nil }
        }
        defaults.set(MacDetailsPane.hidden.rawValue, forKey: Self.detailsKey)
    }

    private func present(_ pane: MacDetailsPane) {
        withAnimation(MacMotion.systemPane) {
            layout.details = pane
            layout.floating = current.detailsPlacement == .docked ? nil : .details
        }
        defaults.set(pane.rawValue, forKey: Self.detailsKey)
    }

    func focusComposer() {
        composerFocusToken += 1
    }

    func beginFind() {
        findToken += 1
    }

    static func ordered(_ roster: RosterModel) -> [BotRow] {
        let lead = hero(in: roster)
        let leadNames = Set(lead.map(\.name))
        var rest = roster.visibleBots.filter { !leadNames.contains($0.name) }
        if lead.isEmpty, let index = rest.firstIndex(where: \.isPrimary), index > 0 {
            rest.insert(rest.remove(at: index), at: 0)
        }
        return lead + rest
    }

    static func hero(in roster: RosterModel) -> [BotRow] {
        roster.visibleBots.filter { $0.isPrimary && !$0.isPinned } + roster.pinned
    }
}

struct MacSidebarResizeHandle: View {
    let width: DragWidth
    @State private var hovering = false

    var body: some View {
        Color.clear
            .frame(width: 8)
            .offset(x: 4)
            .contentShape(Rectangle())
            .onHover { inside in
                hovering = inside
                if inside { NSCursor.resizeLeftRight.push() } else { NSCursor.pop() }
            }
            .gesture(
                DragGesture(minimumDistance: 1, coordinateSpace: .global)
                    .onChanged { drag in width.drag(by: Double(drag.translation.width)) }
                    .onEnded { _ in width.endDrag() }
            )
            .onDisappear {
                if hovering { NSCursor.pop() }
                width.endDrag()
            }
            .accessibilityHidden(true)
    }
}

extension DragWidth {
    static func sidebar(defaults: UserDefaults = .standard) -> DragWidth {
        let stored = defaults.object(forKey: MacMetrics.sidebarWidthKey) as? Double ?? Double(MacLayoutMetrics.sidebarWidth)
        let range = Double(MacLayoutMetrics.sidebarWidthRange.lowerBound)...Double(MacLayoutMetrics.sidebarWidthRange.upperBound)
        return DragWidth(stored: stored, range: range) { defaults.set($0, forKey: MacMetrics.sidebarWidthKey) }
    }
}

extension AppRouter {
    var isFullWindow: Bool {
        if case .computer? = path.last { true } else { false }
    }
}

enum MacMetrics {
    static let sidebarWidthKey = "mac.sidebar.width"
    static let topBarHeight = MacLayoutMetrics.toolbarHeight
    static let topBarCenter = MacLayoutMetrics.toolbarHeight / 2
    static let footerHeight: CGFloat = 52
    static let trafficLightCenter = CGPoint(x: 26, y: 26)
    static let trafficLightPitch: CGFloat = 20
    static let windowControlsWidth: CGFloat = 100
    static let toolbarButton: CGFloat = 28
    static let rowAvatar: CGFloat = 20
    static let heroAvatar: CGFloat = 44
    static let heroTileWidth: CGFloat = 60
    static let rowHeight: CGFloat = 28
    static let rowInset: CGFloat = 8
    static let rowSpacing: CGFloat = 8
}

struct MacShellView<Destination: View>: View {
    @Bindable var roster: RosterModel
    let connection: ConnectionModel
    @Bindable var router: AppRouter
    let bots: BotsKit
    @ViewBuilder let destination: (AppRoute) -> Destination

    @Environment(MacShell.self) private var shell
    @State private var pullRequests = PullRequestInspection(isSideBySide: true)

    var body: some View {
        PalPerf.interval("shell.body") { shellContent }
    }

    private var inspectedBot: String? {
        guard router.path.count == 1, let name = router.currentBotName, roster.bot(named: name) != nil else { return nil }
        return name
    }

    private var shellContent: some View {
        let inspected = inspectedBot
        let allocation = shell.allocation(fullWindow: router.isFullWindow, detailsAvailable: inspected != nil)
        return MacShellLayout(allocation: allocation) {
            MacSidebar(roster: roster, connection: connection, router: router)
                .modifier(MacDockedSidebar(docked: allocation.sidebar == .docked))
                .overlay(alignment: .trailing) {
                    if allocation.sidebar == .docked { MacSidebarResizeHandle(width: shell.sidebarWidth) }
                }
            detail(reservesWindowControls: allocation.sidebar != .docked && !router.isFullWindow && !showsChatToolbar)
            if allocation.detailsPlacement == .docked, let inspected {
                MacDetailsContent(botName: inspected, roster: roster, router: router, bots: bots)
                    .frame(maxWidth: .infinity)
                    .clipped()
                    .transition(.move(edge: .trailing).combined(with: .opacity))
            }
        }
        .environment(\.macWindowControlsInset, allocation.sidebar == .docked || router.isFullWindow ? 0 : MacMetrics.windowControlsWidth)
        .overlay(alignment: .topLeading) {
            if allocation.sidebar != .docked, !router.isFullWindow {
                MacWindowControls()
            }
        }
        .overlay(alignment: .topLeading) {
            if allocation.sidebar == .overlay {
                MacFloatingPanel(edge: .leading, width: allocation.sidebarWidth, identifier: "sidebarOverlay") {
                    MacSidebar(roster: roster, connection: connection, router: router)
                }
            }
        }
        .overlay(alignment: .topTrailing) {
            if allocation.detailsPlacement == .overlay, let inspected {
                MacFloatingPanel(edge: .trailing, width: allocation.details.width, identifier: "detailsOverlay") {
                    MacDetailsContent(botName: inspected, roster: roster, router: router, bots: bots)
                }
            }
        }
        .ignoresSafeArea(.container, edges: .top)
        .background(PalTokens.content)
        .background(MacWindowChrome())
        .onGeometryChange(for: CGFloat.self, of: \.size.width) { shell.windowWidth = $0 }
        .overlay { MacMessageMenuHost() }
        .onChange(of: router.path, initial: true) { _, path in
            guard case .botProfile(let name)? = path.last else { return }
            router.path = [.chat(botName: name)]
            shell.showDetails()
        }
        .onChange(of: roster.bots, initial: true) { _, _ in openLaunchConversationIfNeeded() }
        .onChange(of: router.path.isEmpty) { _, _ in openLaunchConversationIfNeeded() }
        .onChange(of: connection.holdsLaunchConversation) { _, _ in openLaunchConversationIfNeeded() }
        .onChange(of: router.path) { _, _ in shell.closeSidebarOverlay() }
        .onChange(of: router.currentBotName) { _, name in
            guard let name, roster.bot(named: name) != nil else { return }
            roster.rememberOpened(bot: name)
        }
        .onChange(of: pullRequests.openings) { shell.showDetails() }
        .onChange(of: shell.showsDetails) { _, shows in
            if !shows { pullRequests.close() }
        }
        .environment(pullRequests)
    }

    private func openLaunchConversationIfNeeded() {
        guard router.path.isEmpty, !connection.holdsLaunchConversation, let bot = roster.launchBot else { return }
        router.openChat(botName: bot.name)
    }

    private var showsChatToolbar: Bool {
        guard router.path.count == 1, case .chat? = router.path.first else { return false }
        return true
    }

    private func detail(reservesWindowControls: Bool) -> some View {
        VStack(spacing: 0) {
            if reservesWindowControls {
                PalTokens.content.frame(height: MacMetrics.topBarHeight)
            }
            detailStack
        }
    }

    private var detailStack: some View {
        NavigationStack(path: detailPath) {
            Group {
                if let first = router.path.first {
                    destination(first).id(first)
                } else {
                    MacNoChatOpen(router: router)
                }
            }
            .navigationDestination(for: AppRoute.self) { route in
                destination(route)
                    .navigationBarBackButtonHidden(true)
                    .environment(\.botSettingsClose, { router.path = Array(router.path.prefix(1)) })
                    .environment(\.botSettingsSpec, router.currentBotName.flatMap { roster.bot(named: $0)?.spec })
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .clipped()
    }

    private var detailPath: Binding<[AppRoute]> {
        Binding(
            get: { Array(router.path.dropFirst()) },
            set: { router.path = Array(router.path.prefix(1)) + $0 }
        )
    }
}

private struct MacFloatingPanel<Content: View>: View {
    let edge: HorizontalEdge
    let width: CGFloat
    let identifier: String
    @ViewBuilder let content: () -> Content

    @Environment(MacShell.self) private var shell

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: 12, style: .continuous)
        ZStack(alignment: edge == .leading ? .topLeading : .topTrailing) {
            Color.clear
                .contentShape(Rectangle())
                .onTapGesture { shell.closeOverlay() }
                .accessibilityHidden(true)
            content()
                .frame(width: width)
                .clipShape(shape)
                .overlay(shape.strokeBorder(PalTokens.borderStrong))
                .shadow(color: .black.opacity(0.28), radius: 20, y: 16)
                .padding(MacLayoutMetrics.overlayInset)
                .transition(.move(edge: edge == .leading ? .leading : .trailing).combined(with: .opacity))
        }
        .palEscape(.panel) { shell.closeOverlay() }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier(identifier)
    }
}

private struct MacDockedSidebar: ViewModifier {
    let docked: Bool

    func body(content: Content) -> some View {
        content
            .opacity(docked ? 1 : 0)
            .allowsHitTesting(docked)
            .accessibilityHidden(!docked)
    }
}

private struct MacNoChatOpen: View {
    let router: AppRouter

    var body: some View {
        ContentUnavailableView {
            Label("No chat open", palIcon: "bubble.left.and.bubble.right")
        } description: {
            Text("Pick a bot on the left, or create a new one.")
        } actions: {
            Button("New Bot") { router.present(.createBot) }
                .buttonStyle(.borderedProminent)
                .tint(PalTokens.textPrimary)
                .accessibilityIdentifier("emptyNewBot")
        }
    }
}

private struct MacWindowControlsInsetKey: EnvironmentKey {
    static let defaultValue: CGFloat = 0
}

extension EnvironmentValues {
    var macWindowControlsInset: CGFloat {
        get { self[MacWindowControlsInsetKey.self] }
        set { self[MacWindowControlsInsetKey.self] = newValue }
    }
}
#endif
