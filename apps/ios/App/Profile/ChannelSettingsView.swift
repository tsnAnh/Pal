import PalBotProfile
import PalDesign
import PalProtocol
import SwiftUI

struct ChannelSettingsView: View {
    @State private var model: ChannelSettingsModel

    @Environment(\.hermesTheme) private var theme

    init(model: ChannelSettingsModel) {
        _model = State(initialValue: model)
    }

    var body: some View {
        screen
            .task { await model.load() }
            .refreshable { await model.refresh() }
    }

    @ViewBuilder
    private var screen: some View {
        #if os(macOS)
        BotSettingsScreen(title: String(localized: "Channels"), identifier: "channelsScreen", columnWidth: 820) { content }
        #else
        BotSettingsScreen(title: String(localized: "Channels"), identifier: "channelsScreen") { content }
            .navigationDestination(
                item: Binding(
                    get: { model.selection },
                    set: { if $0 == nil { Task { await model.select(nil) } } }
                )
            ) { _ in
                ChannelEditorScreen(model: model)
            }
        #endif
    }

    @ViewBuilder
    private var content: some View {
        switch model.phase {
        case .loading:
            DelayedProgressView().accessibilityIdentifier("channelsLoading")
        case .failed:
            VStack(spacing: 12) {
                Text("Couldn't load channels")
                    .hermesText(.rowSubtitle)
                    .foregroundStyle(Color(theme.palette.textPrimary))
                    .accessibilityIdentifier("channelsLoadFailed")
                Button("Try again") { Task { await model.load() } }
                    .glassButtonStyle()
                    .accessibilityIdentifier("channelsRetry")
            }
        case .ready:
            ChannelNoticeBanner(model: model)
            if model.spaces.isEmpty {
                Text("Connect Slack or Discord to set up channels.")
                    .hermesText(.rowSubtitle)
                    .foregroundStyle(Color(theme.palette.sectionCaption))
                    .padding(.horizontal, PalMetrics.screenMargin + PalMetrics.rowInset)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .accessibilityIdentifier("channelsEmpty")
            } else {
                loaded
            }
        }
    }

    @ViewBuilder
    private var loaded: some View {
        #if os(macOS)
        HStack(alignment: .top, spacing: 0) {
            ChannelListContent(model: model).frame(width: 300)
            ChannelEditorContent(model: model).frame(maxWidth: .infinity)
        }
        #else
        ChannelListContent(model: model)
        #endif
    }
}

struct ChannelEditorScreen: View {
    let model: ChannelSettingsModel

    var body: some View {
        BotSettingsScreen(
            title: model.selection.map { model.title(of: $0) } ?? "",
            identifier: "channelEditorScreen"
        ) {
            ChannelNoticeBanner(model: model)
            ChannelEditorContent(model: model)
        }
    }
}

struct ChannelNoticeBanner: View {
    let model: ChannelSettingsModel

    var body: some View {
        if let notice = model.notice {
            BotSettingsBanner(kind: .failed, text: notice.text, identifier: "channelsNotice", retry: retry(for: notice))
                .padding(.bottom, 12)
        }
    }

    private func retry(for notice: ChannelSettingsModel.Notice) -> (() -> Void)? {
        switch notice {
        case .refreshFailed:
            return { Task { await model.refresh() } }
        case .loadFailed:
            return { Task { await model.reloadSelection() } }
        case .notSaved, .changedElsewhere, .offline:
            return nil
        }
    }
}
