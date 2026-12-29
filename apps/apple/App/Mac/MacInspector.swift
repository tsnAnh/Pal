#if os(macOS)
import PalBotProfile
import PalConnect
import PalDesign
import SwiftUI

struct MacInspector: View {
    let botName: String
    let roster: RosterModel
    let router: AppRouter

    @LazyState private var profile: BotProfileModel
    @LazyState private var routines: RoutinesModel
    @LazyState private var library: LibraryModel
    @LazyState private var suggestions: ConnectedServicesModel
    @State private var creation: NewRoutineModel?

    init(botName: String, roster: RosterModel, router: AppRouter, bots: BotsKit) {
        self.botName = botName
        self.roster = roster
        self.router = router
        _profile = LazyState { BotProfileModel(botName: botName, services: bots.services, roster: roster, sharer: bots.sharer) }
        _routines = LazyState { RoutinesModel(botName: botName, services: bots.services) }
        _library = LazyState { LibraryModel(botName: botName, services: bots.services) }
        _suggestions = LazyState { ConnectedServicesModel(botName: botName, services: bots.services) }
    }

    var body: some View {
        VStack(spacing: 0) {
            InspectorHero(profile: profile, routines: routines, creation: $creation)
            InspectorTabs(
                botName: botName,
                router: router,
                profile: profile,
                routines: routines,
                library: library,
                suggestions: suggestions,
                creation: $creation
            )
        }
        .background(PalTokens.sidebar)
        .overlay(alignment: .leading) { PalHairline(axis: .vertical) }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("botProfileScreen")
        .task { await routines.load() }
        .task { await routines.followOffers() }
        .task { await suggestions.load() }
        .modifier(InspectorPresentations(profile: profile, routines: routines, creation: $creation))
    }
}

private struct InspectorPresentations: ViewModifier {
    let profile: BotProfileModel
    let routines: RoutinesModel
    @Binding var creation: NewRoutineModel?

    @Environment(ActionAutoApprove.self) private var autoApprove

    func body(content: Content) -> some View {
        content
            .task { await profile.load() }
            .task { await profile.refreshMessaging() }
            .onReceive(MessagingChange.publisher(for: profile.botName)) { _ in Task { await profile.messagingChanged() } }
            .task(id: profile.row?.conversationID) { await autoApprove.load(sessionID: profile.row?.conversationID) }
            .toast(Bindable(profile).toast)
            .toast(Bindable(routines).toast)
            .routineRemovalConfirm(routines)
            .macSheet(item: $creation, size: .form) { created in
                NewRoutineSheet(model: created) { creation = nil }
            }
            .macSheet(item: Binding(get: { profile.editing }, set: { if $0 == nil { profile.endEditing() } }), size: .form) { editing in
                EditBotSheet(model: editing) { profile.endEditing() }
            }
            .macConfirm(isPresented: Bindable(profile).confirmsReplacePrimary) {
                MacDialogContent(
                    String(localized: "Replace Primary Bot?"),
                    message: String(localized: "\(profile.displayName) becomes your primary bot. Nothing is copied or deleted."),
                    actions: [
                        MacDialogAction("Replace", identifier: "replacePrimaryConfirm") { Task { await profile.replacePrimary() } },
                        MacDialogAction("Cancel", role: .cancel)
                    ]
                )
            }
    }
}

private struct InspectorTabs: View {
    let botName: String
    let router: AppRouter
    let profile: BotProfileModel
    let routines: RoutinesModel
    let library: LibraryModel
    let suggestions: ConnectedServicesModel
    @Binding var creation: NewRoutineModel?

    @State private var tab = InspectorTab.activity

    var body: some View {
        VStack(spacing: 0) {
            Picker("Show", selection: $tab) {
                ForEach(InspectorTab.allCases) { item in
                    Text(item.title)
                        .tag(item)
                        .accessibilityIdentifier("inspectorTab-\(item.rawValue)")
                }
            }
            .pickerStyle(.segmented)
            .labelsHidden()
            .padding(.horizontal, InspectorMetrics.margin)
            .padding(.top, InspectorMetrics.heroToTabs)
            .padding(.bottom, InspectorMetrics.tabsToContent)
            .accessibilityIdentifier("inspectorTabs")
            switch tab {
            case .activity:
                ScrollView {
                    InspectorActivity(
                        botName: botName,
                        router: router,
                        profile: profile,
                        routines: routines,
                        suggestions: suggestions,
                        creation: $creation
                    )
                    .padding(.horizontal, InspectorMetrics.margin)
                    .padding(.bottom, 24)
                }
                .scrollIndicators(.never)
            case .library:
                LibraryView(model: library, showsChrome: false)
            }
        }
    }
}

enum InspectorMetrics {
    static let margin: CGFloat = 16
    static let heroTop: CGFloat = 64
    static let avatar: CGFloat = 56
    static let heroToTabs: CGFloat = 16
    static let tabsToContent: CGFloat = 4
}
#endif
