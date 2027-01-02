import PalBotProfile
import PalDesign
import SwiftUI

struct PullRequestPlacement {
    let state: PullRequestCardState
    let rowsAbove: Int

    @MainActor
    init?(status: PullRequestStatusModel, rows: [ChatRow], selectedURL: String?) {
        guard let anchor = PullRequestLinks.anchor(in: rows.lazy.map { $0.pullRequestMention }),
              let index = rows.lastIndex(where: { $0.id == anchor }),
              let content = PullRequestCardContent.resolve(phase: status.phase, board: status.board)
        else { return nil }
        state = PullRequestCardState(
            content: content, isLive: status.isLive, updatedAt: status.updatedAt, isDoneExpanded: status.isDoneExpanded,
            selectedURL: selectedURL
        )
        rowsAbove = index + 1
    }

    static func placing(_ placement: PullRequestPlacement?, in ids: [String], lead: Int) -> [String] {
        guard let placement else { return ids }
        var placed = ids
        placed.insert(PullRequestCell.id, at: lead + placement.rowsAbove)
        return placed
    }
}

struct PullRequestCell: View, Equatable {
    static let id = "chat.list.pullRequests"

    let state: PullRequestCardState
    let actions: PullRequestCardActions

    var body: some View {
        PullRequestStatusCard(state: state, actions: actions)
            .padding(.top, ChatMetrics.senderSwitchGap)
            .chatColumn()
    }

    nonisolated static func == (lhs: Self, rhs: Self) -> Bool { lhs.state == rhs.state }
}

private extension ChatRow {
    var pullRequestMention: PullRequestMention {
        if case .assistant(let parsed) = kind {
            return PullRequestMention(rowID: id, isFromBot: true, linksPullRequest: parsed.linksPullRequest)
        }
        return PullRequestMention(rowID: id, isFromBot: false, linksPullRequest: false)
    }
}
