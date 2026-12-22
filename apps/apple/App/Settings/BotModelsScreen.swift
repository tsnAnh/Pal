import PalBotProfile
import PalDesign
import SwiftUI

struct BotModelsScreen: View {
    let hub: SettingsHub
    let back: () -> Void

    @LazyState private var model: BotModelsOverviewModel
    @State private var isRefreshing = false

    init(hub: SettingsHub, back: @escaping () -> Void) {
        self.hub = hub
        self.back = back
        let connection = hub.connection
        let gateway = BotsGateway { method, params in try await connection.rpc(method, params) }
        _model = LazyState { BotModelsOverviewModel(client: BotModelsOverviewClient(gateway: gateway), surfaces: connection.surfaces) }
    }

    var body: some View {
        SettingsPage(
            title: String(localized: "Bot models"), identifier: "botModelsScreen", back: back,
            trailing: { refreshButton },
            content: { content }
        )
        .task { await model.load() }
        .refreshable { await model.load() }
    }

    @ViewBuilder
    private var refreshButton: some View {
        #if os(macOS)
        Button(String(localized: "Refresh")) {
            Task {
                isRefreshing = true
                await model.load()
                isRefreshing = false
            }
        }
        .glassButtonStyle()
        .disabled(isRefreshing)
        .accessibilityIdentifier("botModelsRefreshButton")
        #endif
    }

    @ViewBuilder
    private var content: some View {
        switch model.phase {
        case .loading:
            SettingsCard(identifier: "botModelsLoading") {
                LoadingRow(title: String(localized: "Bot models"), identifier: "botModelsLoadingRow")
            }
        case .failed:
            FailureCard(message: String(localized: "Couldn't load your bots' models."), identifier: "botModelsFailure") {
                Task { await model.load() }
            }
        case .ready:
            VStack(alignment: .leading, spacing: SettingsColumnMetrics.gap) {
                SettingsCardGrid(items: model.rows) { row in
                    BotModelsCard(row: row, bot: hub.roster.bot(named: row.name))
                }
                SettingsFootnote(footnote, identifier: "botModelsFootnote")
            }
        }
    }

    private var footnote: String {
        #if os(macOS)
        String(localized: """
            Chat is the model and reasoning effort each bot's own conversations use. \
            Cloud sessions are chosen when each one starts, and Pal doesn't have that setting yet.
            """)
        #else
        String(localized: """
            Chat is the model and reasoning effort each bot's own conversations use. \
            Cloud sessions are chosen when each one starts, and Pal doesn't have that setting yet. Pull to refresh.
            """)
        #endif
    }
}
