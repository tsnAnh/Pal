import PalBotProfile
import PalDesign
import SwiftUI

struct PullRequestDetailSheet: View {
    let model: PullRequestStatusModel
    let url: String

    private var dismiss = SheetDismiss()

    init(model: PullRequestStatusModel, url: String) {
        self.model = model
        self.url = url
    }

    var body: some View {
        chrome.reportMasked()
    }

    @ViewBuilder
    private var chrome: some View {
        #if os(macOS)
        SheetChrome(
            title: PullRequestWording.detailTitle,
            accessibilityIdentifier: "pullRequestDetail",
            leadingAccessibilityIdentifier: "pullRequestClose",
            onLeading: { dismiss() },
            content: { PullRequestDetailScroll(model: model, url: url).frame(maxWidth: .infinity, maxHeight: .infinity) }
        )
        #else
        PullRequestDetailStack(model: model, url: url) { dismiss() }
        #endif
    }
}

#if os(iOS)
struct PullRequestDetailStack: View {
    let model: PullRequestStatusModel
    let url: String
    let close: () -> Void

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        NavigationStack {
            PullRequestDetailScroll(model: model, url: url)
                .background(Color(theme.palette.sheetBackground))
                .navigationTitle(PullRequestWording.detailTitle)
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) {
                        PalCloseButton(action: close)
                            .accessibilityIdentifier("pullRequestClose")
                    }
                }
                .toolbarTitleDisplayMode(.inline)
        }
    }
}

struct PullRequestDetailPane: View {
    let model: PullRequestStatusModel
    let url: String
    let close: () -> Void

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        VStack(spacing: 0) {
            HStack(spacing: 12) {
                Text(PullRequestWording.detailTitle)
                    .font(.headline)
                    .foregroundStyle(Color(theme.palette.textPrimary))
                    .lineLimit(1)
                    .accessibilityAddTraits(.isHeader)
                Spacer(minLength: 0)
                SheetGlassButton(accessibilityIdentifier: "pullRequestClose", action: close)
            }
            .padding(.horizontal, PalMetrics.screenMargin)
            .padding(.vertical, 8)
            PullRequestDetailScroll(model: model, url: url)
        }
        .frame(maxHeight: .infinity, alignment: .top)
        .background { Color(theme.palette.sheetBackground).ignoresSafeArea() }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("pullRequestDetail")
    }
}
#endif

struct PullRequestDetailScroll: View {
    let model: PullRequestStatusModel
    let url: String

    var body: some View {
        ScrollView {
            PullRequestDetailContent(
                row: model.phase == .revoked ? nil : model.board.row(url), isLive: model.isLive, updatedAt: model.updatedAt
            ) {
                Task { await model.load() }
            }
            .padding(.vertical, PalMetrics.screenMargin)
        }
    }
}

struct PullRequestDetailContent: View {
    let row: PullRequestRow?
    let isLive: Bool
    let updatedAt: Date?
    let retry: () -> Void

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            if let row, let details = row.request.details {
                summary(row.standing, details)
                if row.standing == .unknown { unknownBanner }
                PullRequestFailedChecks(details: details)
                PullRequestFacts(details: details)
            } else {
                noAccess
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func summary(_ standing: PullRequestStanding, _ details: PullRequestDetails) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .top, spacing: 10) {
                PullRequestSymbol(standing: standing)
                Text(PullRequestWording.sentence(standing))
                    .font(.title3.weight(.semibold))
                    .accessibilityAddTraits(.isHeader)
            }
            Text(verbatim: details.title).hermesText(.rowTitle)
            quiet("\(details.shortRepository) \(PullRequestWording.number(details.number))")
            quiet(PullRequestWording.live(isLive, updatedAt: updatedAt))
        }
        .foregroundStyle(Color(theme.palette.textPrimary))
        .fixedSize(horizontal: false, vertical: true)
        .padding(.horizontal, PalMetrics.screenMargin)
    }

    private func quiet(_ text: String) -> some View {
        Text(text)
            .hermesText(.rowSubtitle)
            .foregroundStyle(Color(theme.palette.textTertiary))
    }

    private var unknownBanner: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("Couldn't get the CI status. Everything else was correct at the last update.", tableName: "PullRequestStatus")
                .hermesText(.rowSubtitle)
                .foregroundStyle(Color(theme.palette.textPrimary))
                .fixedSize(horizontal: false, vertical: true)
            Button(action: retry) { Text("Try again", tableName: "PullRequestStatus") }
                .glassButtonStyle()
                .accessibilityIdentifier("pullRequestDetailRetry")
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 10)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(PalTokens.agentBubble, in: RoundedRectangle(cornerRadius: PalMetrics.cardRadius, style: .continuous))
        .padding(.horizontal, PalMetrics.screenMargin)
    }

    private var noAccess: some View {
        VStack(spacing: 8) {
            Text("No access anymore", tableName: "PullRequestStatus")
                .hermesText(.rowTitle)
                .foregroundStyle(Color(theme.palette.textPrimary))
            Text("This content was removed from this device. If you think this is a mistake, contact your admin.", tableName: "PullRequestStatus")
                .hermesText(.rowSubtitle)
                .foregroundStyle(Color(theme.palette.textSecondary))
            if let request = row?.request, let link = URL(string: request.url), link.scheme == "https" {
                Link(destination: link) { Text("Open pull request", tableName: "PullRequestStatus") }
                    .accessibilityIdentifier("pullRequestLink")
            }
        }
        .multilineTextAlignment(.center)
        .frame(maxWidth: .infinity)
        .padding(PalMetrics.screenMargin)
    }
}
