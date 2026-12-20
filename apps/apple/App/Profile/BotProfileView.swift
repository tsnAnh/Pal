import PalBotProfile
import PalChat
import PalConnect
import PalDesign
import SwiftUI

struct BotProfileView: View {
    @State private var model: BotProfileModel
    @State private var services: ConnectedServicesModel
    let router: AppRouter

    @Environment(\.hermesTheme) private var theme
    @Environment(ActionAutoApprove.self) private var autoApprove

    init(model: BotProfileModel, services: ConnectedServicesModel, router: AppRouter) {
        _model = State(initialValue: model)
        _services = State(initialValue: services)
        self.router = router
    }

    var body: some View {
        ScrollView {
            VStack(spacing: 0) {
                BotProfileHero(model: model)
                configureCards
            }
            .padding(.bottom, 32)
        }
        .palSoftScrollEdge(for: .top)
        .environment(\.groupedCardDividers, true)
        .background(Color(theme.palette.sheetBackground).ignoresSafeArea())
        .accessibilityIdentifier("botProfileScreen")
        .toolbar { toolbar }
        .toolbarTitleDisplayMode(.inline)
        .task { await model.load() }
        .task { await model.refreshMessaging() }
        .onAppear { Task { await model.refreshMessaging() } }
        .onReceive(MessagingChange.publisher(for: model.botName)) { _ in Task { await model.messagingChanged() } }
        .task { await services.load() }
        .task(id: model.row?.conversationID) { await autoApprove.load(sessionID: model.row?.conversationID) }
        .toast($model.toast)
        .macSheet(item: Binding(get: { model.editing }, set: { if $0 == nil { model.endEditing() } }), size: .form) { editing in
            EditBotSheet(model: editing) { model.endEditing() }
        }
        .macConfirm(isPresented: $model.confirmsReplacePrimary) {
            MacDialogContent(
                String(localized: "Replace Primary Bot?"),
                message: String(localized: "\(model.displayName) becomes your primary bot. Nothing is copied or deleted."),
                actions: [
                    MacDialogAction(String(localized: "Replace"), identifier: "replacePrimaryConfirm") { Task { await model.replacePrimary() } },
                    MacDialogAction(String(localized: "Cancel"), role: .cancel),
                ]
            )
        }
    }

    @ToolbarContentBuilder
    private var toolbar: some ToolbarContent {
        ToolbarItem(placement: .trailingBar) {
            Button { Task { await model.shareTemplate() } } label: {
                PalIcon("square.and.arrow.up")
            }
            .disabled(model.isSharing)
            .accessibilityLabel(Text("Share as Template"))
            .accessibilityIdentifier("profileShareButton")
        }
        ToolbarItem(placement: .trailingBar) {
            Menu {
                if !model.isPrimary {
                    Button { model.confirmsReplacePrimary = true } label: { Label("Replace Primary Bot…", palIcon: "star") }
                        .accessibilityIdentifier("profileReplacePrimary")
                }
                Button { model.copyID() } label: { Label("Copy ID", palIcon: "doc.on.doc") }
                    .accessibilityIdentifier("profileCopyID")
            } label: {
                PalIcon("ellipsis")
            }
            .accessibilityLabel(Text("More"))
            .accessibilityIdentifier("profileMoreButton")
        }
    }

    private func openMessaging(_ provider: MessagingProvider, route: AppRoute) {
        Task { await model.tapMessaging(provider) { router.push(route) } }
    }

    private var libraryCard: some View {
        GroupedCard(accessibilityIdentifier: "profileLibraryCard") {
            SettingsRow.navigate(
                String(localized: "Library"),
                icon: .symbol("books.vertical"),
                accessibilityIdentifier: "profileLibraryRow"
            ) { router.push(.library(botName: model.botName)) }
            SettingsRow.navigate(
                String(localized: "Computer"),
                value: model.computer?.text ?? "",
                icon: .symbol("display"),
                accessibilityIdentifier: "profileComputerRow"
            ) { router.push(.computer(botName: model.botName)) }
        }
    }

    private var connectedApps: some View {
        ProfileConnectedApps(apps: services.apps) { app in
            router.presentConnectApps(profile: model.botName, focus: app.id, zoom: .connectApp(id: app.id))
        }
    }

    private var leadingCards: some View {
        VStack(spacing: 0) {
            if services.hasExpiredSignIn {
                connectedApps
                libraryCard.padding(.top, ProfileMetrics.cardGap)
            } else {
                libraryCard
                connectedApps.padding(.top, services.apps.isEmpty ? 0 : ProfileMetrics.cardToCaption)
            }
        }
    }

    private var configureCards: some View {
        VStack(spacing: 0) {
            leadingCards
                .padding(.top, ProfileMetrics.editToCards)
            SectionCaption(String(localized: "Configure bot"), accessibilityIdentifier: "profileConfigureCaption")
                .padding(.top, ProfileMetrics.cardToCaption)
                .padding(.bottom, ProfileMetrics.captionToCard)
            ProfileConfigureCard(model: model, router: router, openMessaging: openMessaging)
            GroupedCard(accessibilityIdentifier: "profileNotificationsCard") {
                SettingsRow.toggle(
                    String(localized: "Notifications"),
                    isOn: Binding(get: { model.notificationsOn }, set: { model.setNotifications($0) }),
                    minimumHeight: ProfileMetrics.toggleRowHeight,
                    accessibilityIdentifier: "profileNotificationsToggle"
                )
            }
            .padding(.top, ProfileMetrics.cardGap)
            Text("Get notified when this Bot finishes or is waiting for you")
                .hermesText(.footnoteCaption)
                .foregroundStyle(Color(theme.palette.sectionCaption))
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.horizontal, PalMetrics.screenMargin + PalMetrics.rowInset)
                .padding(.top, ProfileMetrics.toggleToFooter)
                .accessibilityIdentifier("profileNotificationsFooter")
            AutoApproveCard(sessionID: model.row?.conversationID, upworkConnected: services.services.isConnected(.upwork))
        }
    }
}

enum ProfileMetrics {
    static let avatarDiameter: CGFloat = 88
    static let avatarTop: CGFloat = 12
    static let avatarToName: CGFloat = 16
    static let nameToStatus: CGFloat = 4
    static let statusToAbout: CGFloat = 8
    static let aboutToEdit: CGFloat = 12
    static let aboutLineLimit = 3
    static let heroMargin: CGFloat = 32
    static let editToCards: CGFloat = 28
    static let cardToCaption: CGFloat = 24
    static let captionToCard: CGFloat = 8
    static let cardGap: CGFloat = 20
    static let toggleRowHeight: CGFloat = 52
    static let toggleToFooter: CGFloat = 8
    static let appTile: CGFloat = 30
    static let appTileRadius: CGFloat = 8
    static let appTileGap: CGFloat = 12
    static let appRowPadding: CGFloat = 10
    static let appRowMinHeight: CGFloat = 52
}
