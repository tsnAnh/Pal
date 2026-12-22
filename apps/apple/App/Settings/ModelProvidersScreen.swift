import PalBotProfile
import PalDesign
import SwiftUI

struct ModelProvidersScreen: View {
    let hub: SettingsHub
    var embedded = false
    var back: () -> Void = {}

    @State private var model: ModelProvidersModel

    init(hub: SettingsHub, embedded: Bool = false, back: @escaping () -> Void = {}) {
        self.hub = hub
        self.embedded = embedded
        self.back = back
        _model = State(initialValue: hub.modelProvidersModel())
    }

    private var title: String {
        #if os(macOS)
        SettingsDestination.modelProviders.sidebarTitle
        #else
        SettingsDestination.modelProviders.title
        #endif
    }

    var body: some View {
        Group {
            if embedded {
                VStack(alignment: .leading, spacing: PalMetrics.cardGap) { content }
                    .padding(.horizontal, PalMetrics.screenMargin)
            } else {
                SettingsPage(
                    title: title, identifier: "modelProvidersScreen", back: back,
                    trailing: { refreshButton },
                    content: { content }
                )
            }
        }
        .task { await model.load() }
        .refreshable { await model.load() }
        .tracksProviderSignIns(model)
        .providerRemovalConfirmation(model)
    }

    @ViewBuilder
    private var refreshButton: some View {
        #if os(macOS)
        Button("Refresh") { Task { await model.load() } }
            .glassButtonStyle()
            .disabled(model.isLoading)
            .accessibilityIdentifier("providersRefreshButton")
        #endif
    }

    @ViewBuilder
    private var content: some View {
        if !model.hasLoaded && model.loadFailed {
            FailureCard(message: ModelProvidersModel.loadFailureText, identifier: "modelProvidersFailure") {
                Task { await model.load() }
            }
        } else if !model.hasLoaded {
            SettingsCard(identifier: "modelProvidersLoading") {
                LoadingRow(title: "Model providers", identifier: "modelProvidersLoadingRow")
            }
        } else if model.providers.isEmpty {
            SettingsFootnote("No model providers are available.", identifier: "modelProvidersEmpty")
        } else {
            loaded
        }
    }

    @ViewBuilder
    private var loaded: some View {
        SettingsSearchRow(prompt: "Search providers", text: $model.query, identifier: "modelProvidersSearch")
        let sections = model.sections
        ForEach(sections) { section in
            ProviderGroupSection(section: section, model: model)
        }
        if sections.isEmpty { noMatch }
        SettingsFootnote(
            model.loadFailed ? ModelProvidersModel.refreshFailureText : ModelProvidersModel.footnoteText,
            identifier: "modelProvidersFootnote")
    }

    @ViewBuilder
    private var noMatch: some View {
        #if os(macOS)
        SettingsCard(identifier: "modelProvidersNoMatchCard") {
            SettingsPlaceholderRow(ModelProvidersModel.noMatchText, identifier: "modelProvidersNoMatch")
        }
        #else
        SettingsFootnote(ModelProvidersModel.noMatchText, identifier: "modelProvidersNoMatch")
        #endif
    }
}

extension SettingsHub {
    @MainActor
    func modelProvidersModel() -> ModelProvidersModel {
        let connection = connection
        let profile = roster.bots.first(where: \.isDefault)?.name
        let gateway = BotsGateway { method, params in try await connection.rpc(method, params) }
        return ModelProvidersModel(client: ModelProvidersClient(gateway: gateway, profile: profile), surfaces: connection.surfaces)
    }
}
