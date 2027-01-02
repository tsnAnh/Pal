import PalBotProfile
import PalDesign
import SwiftUI

struct PullRequestCardState: Equatable {
    let content: PullRequestCardContent
    let isLive: Bool
    let updatedAt: Date?
    let isDoneExpanded: Bool
    let selectedURL: String?
}

struct PullRequestCardActions {
    let open: (String) -> Void
    let toggleDone: () -> Void
    let retry: () -> Void
}

struct PullRequestStatusCard: View {
    let state: PullRequestCardState
    let actions: PullRequestCardActions

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            content
        }
        .frame(maxWidth: PullRequestLayout.maxWidth + 2 * ChatMetrics.edgeMargin, alignment: .leading)
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("pullRequestCard")
    }

    @ViewBuilder
    private var content: some View {
        switch state.content {
        case .loading:
            bubble { Text("Loading…", tableName: "PullRequestStatus").hermesText(.chatBody) }
        case .failed:
            notice(
                title: String(localized: "Couldn't load pull requests", table: "PullRequestStatus"),
                message: String(localized: "Check the connection and try again.", table: "PullRequestStatus"),
                retries: true
            )
        case .empty:
            notice(
                title: String(localized: "No pull requests yet", table: "PullRequestStatus"),
                message: String(localized: "When the bot follows a pull request, its status card shows here.", table: "PullRequestStatus"),
                retries: false
            )
            if !state.isLive { bubble { staleNotice } }
        case .revoked:
            notice(title: String(localized: "No access anymore", table: "PullRequestStatus"), message: nil, retries: false)
        case .requests(let board):
            requests(board)
        }
    }

    @ViewBuilder
    private func requests(_ board: PullRequestBoard) -> some View {
        if board.rows.count == 1, let only = board.rows.first {
            VStack(alignment: .leading, spacing: 0) {
                PullRequestRowView(row: only, isSelected: only.id == state.selectedURL) { actions.open(only.id) }
                if !state.isLive { staleNotice.padding(PullRequestLayout.rowInset) }
            }
            .background(PalTokens.agentBubble, in: RoundedRectangle(cornerRadius: ChatMetrics.bubbleRadius, style: .continuous))
            .clipShape(RoundedRectangle(cornerRadius: ChatMetrics.bubbleRadius, style: .continuous))
            .padding(.horizontal, ChatMetrics.edgeMargin)
        } else {
            bubble { Text(PullRequestWording.intro(needsYou: board.needsYouCount)).hermesText(.chatBody) }
            if !state.isLive { bubble { staleNotice } }
            PullRequestGroupedList(board: board, isDoneExpanded: state.isDoneExpanded, selectedURL: state.selectedURL, actions: actions)
                .padding(.horizontal, ChatMetrics.edgeMargin - PalMetrics.screenMargin)
        }
    }

    private var staleNotice: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(PullRequestWording.stale(updatedAt: state.updatedAt)).hermesText(.rowSubtitle)
            retryButton
        }
        .accessibilityIdentifier("pullRequestStale")
    }

    private var retryButton: some View {
        Button(action: actions.retry) { Text("Try again", tableName: "PullRequestStatus") }
            .glassButtonStyle()
            .accessibilityIdentifier("pullRequestRetry")
    }

    private func notice(title: String, message: String?, retries: Bool) -> some View {
        bubble {
            VStack(alignment: .leading, spacing: 8) {
                Text(title).hermesText(.chatBody).fontWeight(.semibold)
                if let message { Text(message).hermesText(.rowSubtitle) }
                if retries { retryButton }
            }
        }
    }

    private func bubble(@ViewBuilder _ content: () -> some View) -> some View {
        content()
            .foregroundStyle(Color(theme.palette.textPrimary))
            .fixedSize(horizontal: false, vertical: true)
            .padding(.horizontal, ChatMetrics.bubbleHorizontalPadding)
            .padding(.vertical, ChatMetrics.bubbleVerticalPadding)
            .background(PalTokens.agentBubble, in: RoundedRectangle(cornerRadius: ChatMetrics.bubbleRadius, style: .continuous))
            .padding(.horizontal, ChatMetrics.edgeMargin)
    }
}

struct PullRequestGroupedList: View {
    let board: PullRequestBoard
    let isDoneExpanded: Bool
    let selectedURL: String?
    let actions: PullRequestCardActions

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        GroupedCard(accessibilityIdentifier: "pullRequestList") {
            ForEach(sections, id: \.self) { group in
                section(group, rows: board.rows(in: group))
            }
        }
        .environment(\.groupedCardDividers, true)
    }

    private var sections: [PullRequestGroup] {
        PullRequestGroup.allCases.filter { !board.rows(in: $0).isEmpty }
    }

    private func section(_ group: PullRequestGroup, rows: [PullRequestRow]) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            if group == .done {
                doneToggle(count: rows.count)
            } else {
                heading(group, count: rows.count)
            }
            if group != .done || isDoneExpanded {
                ForEach(rows) { row in
                    if row.id != rows.first?.id {
                        PalHairline(color: Color(theme.palette.separator))
                            .padding(.leading, PullRequestLayout.textInset)
                    }
                    PullRequestRowView(row: row, isSelected: row.id == selectedURL) { actions.open(row.id) }
                }
            }
        }
    }

    private func heading(_ group: PullRequestGroup, count: Int) -> some View {
        Text(PullRequestWording.group(group, count: count))
            .hermesText(.sectionCaption)
            .fontWeight(.semibold)
            .foregroundStyle(Color(theme.palette.textSecondary))
            .padding(.horizontal, PullRequestLayout.rowInset)
            .padding(.top, 10)
            .padding(.bottom, 2)
            .accessibilityAddTraits(.isHeader)
    }

    private func doneToggle(count: Int) -> some View {
        Button(action: actions.toggleDone) {
            HStack(spacing: 12) {
                Text(PullRequestWording.group(.done, count: count))
                    .hermesText(.sectionCaption)
                    .fontWeight(.semibold)
                    .frame(maxWidth: .infinity, alignment: .leading)
                PalIcon(isDoneExpanded ? "chevron.down" : "chevron.forward", ink: .secondary)
                    .font(.footnote.weight(.semibold))
                    .accessibilityHidden(true)
            }
            .foregroundStyle(Color(theme.palette.textSecondary))
            .padding(.horizontal, PullRequestLayout.rowInset)
            .frame(minHeight: PalMetrics.rowMinimumHeight)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityIdentifier("pullRequestDone")
    }
}
