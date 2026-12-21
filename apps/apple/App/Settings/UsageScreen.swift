import PalDesign
import PalSettings
import SwiftUI

struct UsageScreen: View {
    let hub: SettingsHub
    let back: () -> Void

    @LazyState private var model: UsageModel

    init(hub: SettingsHub, back: @escaping () -> Void) {
        self.hub = hub
        self.back = back
        _model = LazyState { UsageModel(surfaces: hub.connection.surfaces) }
    }

    var body: some View {
        SettingsPage(
            title: String(localized: "Usage"), identifier: "usageScreen", back: back,
            trailing: { UsageRefreshButton(isRefreshing: model.isRefreshing, action: refresh) },
            content: { content }
        )
        .refreshable { await model.refresh(api: hub.api) }
        .task { await model.load(api: hub.api) }
    }

    @ViewBuilder
    private var content: some View {
        switch model.state {
        case .loading:
            SettingsCard(identifier: "usageLoading") {
                LoadingRow(title: String(localized: "Usage"), identifier: "usageLoadingRow")
            }
        case .failed(let message):
            FailureCard(message: message, identifier: "usageFailure", retry: refresh)
        case .loaded(let overview):
            if overview.accounts.isEmpty {
                SettingsCard(identifier: "usageEmpty") {
                    SettingsPlaceholderRow(String(localized: "No accounts connected yet"), identifier: "usageEmptyRow")
                }
            } else {
                TimelineView(.everyMinute) { timeline in
                    VStack(alignment: .leading, spacing: SettingsColumnMetrics.gap) {
                        if let headline = overview.headlineSource {
                            UsageHero(headline: headline, now: timeline.date)
                        }
                        ForEach(overview.accounts) { UsageAccountCard(account: $0, now: timeline.date) }
                    }
                }
            }
            if let failure = model.refreshFailure {
                SettingsFootnote(failure, identifier: "usageRefreshFailure")
            }
        }
    }

    private func refresh() {
        Task { await model.refresh(api: hub.api) }
    }
}

struct UsageRefreshButton: View {
    let isRefreshing: Bool
    let action: () -> Void

    var body: some View {
        #if os(macOS)
        Button(action: action) {
            HStack(spacing: 6) {
                if isRefreshing { ProgressView().controlSize(.small) }
                Text("Refresh")
            }
        }
        .glassButtonStyle()
        .disabled(isRefreshing)
        .accessibilityIdentifier("usageRefreshButton")
        #endif
    }
}
