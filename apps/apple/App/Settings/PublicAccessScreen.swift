import PalBotProfile
import PalDesign
import SwiftUI

enum PublicAccessCopy {
    static let title = "Public access"
    static let rowSubtitle = "Addresses outside services use to reach your bot"
    static let blindSpots = "The tunnel or proxy that makes your computer reachable lives outside Pal, so the app can't see inside it. It can only tell whether the public address answers, resolves and has a valid certificate."
    static let secretNote = "Shown once, copy it into GitHub now."
}

extension WebhookRoutesModel {
    @MainActor
    static func make(hub: SettingsHub) -> WebhookRoutesModel {
        let connection = hub.connection
        let gateway = BotsGateway { method, params in try await connection.rpc(method, params) }
        return WebhookRoutesModel(client: WebhookRoutesClient(gateway: gateway), surfaces: connection.surfaces)
    }
}

struct PublicAccessScreen: View {
    let hub: SettingsHub
    let back: () -> Void

    @LazyState private var model: WebhookRoutesModel
    @State private var adding = false

    init(hub: SettingsHub, back: @escaping () -> Void) {
        self.hub = hub
        self.back = back
        _model = LazyState { WebhookRoutesModel.make(hub: hub) }
    }

    @ViewBuilder
    private var addButton: some View {
        #if os(macOS)
        Button("Add address") { adding = true }
            .glassButtonStyle(prominent: true)
            .accessibilityIdentifier("publicAccessAddButton")
        #else
        Button { adding = true } label: { PalIcon("plus") }
            .accessibilityLabel(Text("Add a public address"))
            .accessibilityIdentifier("publicAccessAddButton")
        #endif
    }

    var body: some View {
        SettingsPage(
            title: PublicAccessCopy.title, identifier: "publicAccessScreen", back: back,
            trailing: {
                if model.canManage { addButton }
            },
            content: { PublicAccessContent(model: model, adding: $adding) }
        )
        .task { await model.refresh() }
        .refreshable { await model.refresh() }
    }
}

struct PublicAccessContent: View {
    let model: WebhookRoutesModel
    @Binding var adding: Bool

    @State private var removing: WebhookRoute?

    var body: some View {
        VStack(alignment: .leading, spacing: PalMetrics.cardGap) {
            hero
            if let footnote = model.footnote {
                SettingsFootnote(footnote, identifier: "publicAccessFootnote")
            }
            if model.canManage { routesSection }
            VStack(alignment: .leading, spacing: PalMetrics.captionToCardGap) {
                SettingsCaption("What the app can't see", identifier: "publicAccessBlindSpotsCaption")
                SettingsFootnote(PublicAccessCopy.blindSpots, identifier: "publicAccessBlindSpots")
            }
        }
        .macSheet(isPresented: $adding, onDismiss: { model.clearIssuedSecret(); model.resetAdd() }, size: .form, content: {
            AddPublicRouteSheet(model: model) { adding = false }
        })
        .macAlert(isPresented: Binding(get: { model.notice != nil }, set: { if !$0 { model.notice = nil } })) {
            MacDialogContent(
                String(localized: "Public access"),
                message: model.notice ?? "",
                actions: [MacDialogAction("OK", role: .cancel)]
            )
        }
        .macConfirm(item: $removing) { route in
            MacDialogContent(
                String(localized: "Remove this public address?"),
                message: String(localized: "Services using \(route.name) will stop reaching your bot."),
                actions: [
                    MacDialogAction("Remove", role: .destructive, identifier: "publicAccessRemoveConfirm") { Task { await model.remove(route.name) } },
                    MacDialogAction("Cancel", role: .cancel),
                ]
            )
        }
    }

    private var hero: some View {
        SettingsHeroLayout {
            SettingsHeroLabel(text: String(localized: "Public address"))
            SettingsHeroValue(text: addressText, monospaced: true, compact: true, identifier: "publicAccessAddress")
            if let hint = model.list?.missingSettingHint {
                SettingsHeroDetail(text: hint, identifier: "publicAccessAddressHint")
            }
            SettingsHeroButtons {
                Button("Refresh") { Task { await model.refresh() } }
                    .glassButtonStyle()
                    .accessibilityIdentifier("publicAccessRefresh")
            }
        }
    }

    private var addressText: String {
        switch model.phase {
        case .loading: String(localized: "Checking…")
        case .ready(let list): list.publicAddressText
        case .unsupported, .notOwner, .unavailable: String(localized: "Unknown")
        }
    }

    @ViewBuilder
    private var routesSection: some View {
        VStack(alignment: .leading, spacing: PalMetrics.captionToCardGap) {
            SettingsCaption("Addresses", identifier: "publicAccessRoutesCaption")
            if model.routes.isEmpty {
                SettingsCard(identifier: "publicAccessEmptyCard") {
                    SettingsPlaceholderRow("No public addresses yet", identifier: "publicAccessEmptyRow")
                }
            } else {
                ForEach(model.routes) { route in
                    PublicRouteCard(route: route, model: model) { removing = route }
                }
            }
        }
    }
}
