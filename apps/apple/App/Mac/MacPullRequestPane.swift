#if os(macOS)
import PalBotProfile
import PalDesign
import SwiftUI

struct MacDetailsContent: View {
    let botName: String
    let roster: RosterModel
    let router: AppRouter
    let bots: BotsKit

    @Environment(PullRequestInspection.self) private var pullRequests

    var body: some View {
        if let selection = pullRequests.selection, selection.botName == botName {
            MacPullRequestPane(selection: selection) { pullRequests.close() }
        } else {
            MacInspector(botName: botName, roster: roster, router: router, bots: bots)
                .id(botName)
        }
    }
}

private struct MacPullRequestPane: View {
    let selection: PullRequestSelection
    let close: () -> Void

    var body: some View {
        VStack(spacing: 0) {
            HStack(spacing: 12) {
                Text(PullRequestWording.detailTitle)
                    .font(.headline)
                    .foregroundStyle(PalTokens.textPrimary)
                    .lineLimit(1)
                    .accessibilityAddTraits(.isHeader)
                Spacer(minLength: 0)
                MacToolbarButton(systemName: "xmark", label: String(localized: "Close"), identifier: "pullRequestClose", action: close)
            }
            .padding(.leading, InspectorMetrics.margin)
            .padding(.trailing, 12)
            .frame(height: MacMetrics.topBarHeight)
            PullRequestDetailScroll(model: selection.model, url: selection.url)
        }
        .frame(maxHeight: .infinity, alignment: .top)
        .background(PalTokens.sidebar)
        .overlay(alignment: .leading) { PalHairline(axis: .vertical) }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("pullRequestDetail")
        .reportMasked()
    }
}
#endif
