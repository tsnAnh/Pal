import PalClient
import PalRoster
import Observation
#if os(iOS)
import UIKit
#endif

enum AppRoute: Hashable {
    case chat(botName: String)
    case botProfile(botName: String)
    case botThread(BotThreadRoute)
    case library(botName: String)
    case routines(botName: String, focus: String? = nil)
    case slack(botName: String)
    case discord(botName: String)
    case telegram(botName: String)
    case messagingSettings(botName: String)
    case channels(botName: String)
    case botModel(botName: String)
    case botKeys(botName: String)
    case botVault(botName: String)
    case computer(botName: String)
    case room(roomID: String)
    case kanban
}

enum AppSheet: String, Identifiable {
    case settings
    case createBot
    case connectApps
    case kanban

    var id: String { rawValue }
}

enum AppCapability: Hashable {
    case botProfile
    case shareAsTemplate
    case connectApps
    case kanban
}

enum BotMenuAction: CaseIterable, Identifiable {
    case viewProfile
    case shareAsTemplate

    var id: Self { self }
}

@MainActor
@Observable
final class AppRouter {
    var path: [AppRoute] = [] {
        didSet {
            let kept = plainRoutes.intersection(path)
            if kept != plainRoutes { plainRoutes = kept }
        }
    }
    var sheet: AppSheet?
    var isSearching = false
    var renamingBot: String?
    var deletingBot: String?
    private(set) var capabilities: Set<AppCapability>
    private(set) var connectAppsProfile: String?
    private(set) var connectAppsFocus: String?
    private(set) var connectAppsSetup: AppsSetupRequest?
    private(set) var settingsDestination: SettingsDestination?
    private(set) var settingsAfterSearch: SettingsDestination?
    private(set) var settingsWindowRequests = 0
    private(set) var plainRoutes: Set<AppRoute> = []
    private(set) var connectAppsZoom: ZoomSource?
    @ObservationIgnored private var shareAsTemplateHandler: ((String) -> Void)?

    init(capabilities: Set<AppCapability> = []) {
        self.capabilities = capabilities
    }

    func push(_ route: AppRoute) {
        path.append(route)
    }

    func zoomSource(for route: AppRoute) -> ZoomSource? {
        plainRoutes.contains(route) ? nil : ZoomSource(route: route)
    }

    private func openPlain(_ route: AppRoute, replacing: Bool) {
        plainRoutes.insert(route)
        if replacing { path = [route] } else { path.append(route) }
    }

    func present(_ sheet: AppSheet) {
        if sheet == .settings {
            presentSettings(destination: nil)
        } else {
            self.sheet = sheet
        }
    }

    func presentSettings(destination: SettingsDestination?) {
        settingsDestination = destination
        #if os(macOS)
        settingsWindowRequests += 1
        #else
        sheet = .settings
        #endif
    }

    func openAppSetup(profile: String?, service: String) {
        openApps(profile: profile, focus: "connector:\(service)", setup: AppsSetupRequest())
    }

    func openApps(profile: String? = nil, focus appID: String? = nil, setup: AppsSetupRequest? = nil, zoom: ZoomSource? = nil) {
        connectAppsProfile = profile
        connectAppsFocus = appID
        connectAppsSetup = setup
        connectAppsZoom = zoom
        #if os(macOS)
        presentSettings(destination: .apps)
        #else
        sheet = .connectApps
        #endif
    }

    var appsRequest: AppsRequest {
        AppsRequest(profile: connectAppsProfile, focus: connectAppsFocus, setup: connectAppsSetup)
    }

    func presentKanban() {
        switch Self.kanbanPlacement {
        case .pushed: if path.last != .kanban { push(.kanban) }
        case .mainColumn: path = [.kanban]
        case .cover: sheet = .kanban
        }
    }

    var isKanbanPresented: Bool {
        get { sheet == .kanban }
        set { if !newValue, sheet == .kanban { dismissSheet() } }
    }

    private enum KanbanPlacement { case pushed, mainColumn, cover }

    private static var kanbanPlacement: KanbanPlacement {
        #if os(iOS)
        UIDevice.current.userInterfaceIdiom == .phone ? .pushed : .cover
        #else
        .mainColumn
        #endif
    }

    func dismissSheet() {
        sheet = nil
    }

    func openSearch() {
        isSearching = true
    }

    func closeSearch() {
        isSearching = false
    }

    func presentSettingsFromSearch(_ destination: SettingsDestination) {
        settingsAfterSearch = destination
        closeSearch()
    }

    func searchDidClose() {
        guard let destination = settingsAfterSearch else { return }
        settingsAfterSearch = nil
        presentSettings(destination: destination)
    }

    func open(_ item: SearchItem, openFile: (FileHit) -> Void) {
        switch item {
        case .bot(let hit): openChat(botName: hit.botName)
        case .message(let hit): openChat(botName: hit.botName)
        case .groupChat(let hit): openRoom(id: hit.roomID)
        case .routine(let hit): openRoutines(botName: hit.botName)
        case .file(let hit): openFile(hit)
        }
    }

    func pop() {
        if !path.isEmpty { path.removeLast() }
    }

    func popToRoot() {
        path.removeAll()
    }

    func openChat(botName: String) {
        isSearching = false
        sheet = nil
        if path.last != .chat(botName: botName) { openPlain(.chat(botName: botName), replacing: true) }
    }

    func openRoutines(botName: String) {
        openChat(botName: botName)
        push(.routines(botName: botName))
    }

    func openSlack(botName: String) {
        isSearching = false
        sheet = nil
        if path.last != .slack(botName: botName) { push(.slack(botName: botName)) }
    }

    func openRoom(id roomID: String) {
        isSearching = false
        sheet = nil
        if path.last != .room(roomID: roomID) { openPlain(.room(roomID: roomID), replacing: true) }
    }

    func supports(_ action: BotMenuAction) -> Bool {
        switch action {
        case .viewProfile: capabilities.contains(.botProfile)
        case .shareAsTemplate: capabilities.contains(.shareAsTemplate)
        }
    }

    func registerShareAsTemplate(_ handler: @escaping (String) -> Void) {
        shareAsTemplateHandler = handler
        capabilities.insert(.shareAsTemplate)
    }

    func perform(_ action: BotMenuAction, botName: String, zooms: Bool = false) {
        guard supports(action) else { return }
        switch action {
        case .viewProfile:
            if zooms { push(.botProfile(botName: botName)) } else { openPlain(.botProfile(botName: botName), replacing: false) }
        case .shareAsTemplate: shareAsTemplateHandler?(botName)
        }
    }

    func openChat(from target: PushTarget, in roster: RosterModel) {
        let name = roster.bot(named: target.profile)?.name
            ?? target.sessionID.flatMap { roster.botName(forSessionID: $0) }
            ?? target.profile
        openChat(botName: name)
    }

    func dropUnresolvedChat(in roster: RosterModel) {
        guard roster.isLoaded, case .chat(let name)? = path.last, roster.bot(named: name) == nil else { return }
        popToRoot()
    }

    @discardableResult
    func openChat(sessionID: String, in roster: RosterModel) -> Bool {
        guard let name = roster.botName(forSessionID: sessionID) else { return false }
        openChat(botName: name)
        return true
    }
}
