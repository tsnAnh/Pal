import PalBotProfile
import PalChat
import PalDesign
import PalDiagnostics
import PalProtocol
import SwiftUI

struct ChatTranscriptList: View {
    let model: ChatModel
    let scroll: ChatListControl
    let teach: TeachModel
    let router: AppRouter

    @State private var connectionIsSlow = false
    @LazyState private var desk: ChatDeskFeed
    @LazyState private var pullRequests: PullRequestStatusFeed
    @State private var openedPullRequest: PullRequestSelection?
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    init(model: ChatModel, scroll: ChatListControl, teach: TeachModel, router: AppRouter) {
        self.model = model
        self.scroll = scroll
        self.teach = teach
        self.router = router
        _desk = LazyState { ChatDeskFeed(botName: model.bot.name, connection: model.roster.connection) }
        _pullRequests = LazyState { PullRequestStatusFeed(botName: model.bot.name, connection: model.roster.connection) }
    }

    var body: some View {
        let _ = PalPerf.event("chat.scroll.body") // swiftlint:disable:this redundant_discardable_let
        let _ = ChatOpenMetrics.listBody() // swiftlint:disable:this redundant_discardable_let
        ChatTranscriptEntries(
            model: model, scroll: scroll, router: router, desk: desk.desk, pullRequests: pullRequests.model,
            openPullRequest: { openedPullRequest = PullRequestSelection(id: $0) }, connectionIsSlow: connectionIsSlow
        )
            .reportMasked(.transcript)
            .task(id: model.bot.name) { await desk.run() }
            .task(id: model.bot.name) { await model.offerFeed.run() }
            .modifier(PullRequestStatusPresentation(model: model, feed: pullRequests, opened: $openedPullRequest))
            .overlay { ChatOpeningOverlay(model: model, hidesIntro: !desk.desk.cards.isEmpty) }
            .safeAreaInset(edge: .top, spacing: 0) { TeachBanner(model: teach, surface: .chat) }
            .safeAreaInset(edge: .top, spacing: 0) { ChatAutoApproveBanner(model: model) }
            .teachPresentations(teach, surface: .chat)
            .modifier(ChatOlderPaging(model: model, scroll: scroll))
            .modifier(ChatScreenAccessibility(model: model))
            .paneOverflowProbe("chat.pane")
            .overlay(alignment: .bottom) {
                if showsJumpButton {
                    ChatJumpToNewest(scroll: scroll)
                        .padding(.bottom, 4)
                        .transition(pop.transition)
                }
            }
            .animation(pop.animation, value: showsJumpButton)
            .modifier(ChatFindReveal(model: model, scroll: scroll))
            .task(id: model.connection) {
                connectionIsSlow = false
                guard model.connection != .live else { return }
                guard await LoadingPolicy.waited(model.connection == .reconnecting ? Self.reconnectingNoticeDelay : Self.catchUpNoticeDelay) else { return }
                connectionIsSlow = model.connection != .live
            }
    }

    private static let reconnectingNoticeDelay = Duration.seconds(1)
    private static let catchUpNoticeDelay = LoadingPolicy.catchUpNoticeWindow

    private var pop: PalMotion.Pop { PalMotion.Pop(reduceMotion: reduceMotion) }

    private var showsJumpButton: Bool {
        ChatJumpButtonPolicy.shows(scrollWants: scroll.showsJumpButton, finding: model.isFinding, newestIsQuestion: model.newestRowIsQuestion)
    }
}

enum ChatJumpButtonPolicy {
    static func shows(scrollWants: Bool, finding: Bool, newestIsQuestion: Bool) -> Bool {
        scrollWants && !finding && !newestIsQuestion
    }
}

private struct ChatTranscriptEntries: View {
    let model: ChatModel
    let scroll: ChatListControl
    let router: AppRouter
    let desk: ChatDeskModel
    let pullRequests: PullRequestStatusModel
    let openPullRequest: (String) -> Void
    let connectionIsSlow: Bool

    private func openModelProviders() {
        router.presentSettings(destination: .modelProviders)
    }

    var body: some View {
        let _ = PalPerf.event("chat.list.body") // swiftlint:disable:this redundant_discardable_let
        let source = model.rowContextSource
        let ink = BubblePalette.ink(accent: source.accent)
        let rows = model.rows
        let lead = rows.isEmpty ? 0 : 1
        let cards = desk.cards
        let footer = ChatListFooter(
            connection: model.connection, isCatchingUp: model.isCatchingUp, connectionIsSlow: connectionIsSlow,
            showsWorkingRow: model.isRunning && !model.hasPendingPrompt, workingStatus: model.workingStatus, ink: ink, avatar: model.bot.spec
        )
        let older = OlderHistoryCell(state: model.olderHistory, ink: ink) { model.wantOlder() }
        let status = pullRequestState
        let history = (lead == 1 ? [OlderHistoryCell.id] : []) + model.rowIDs
        let trailing = (status == nil ? [] : [PullRequestCell.id]) + [ChatListFooter.id]
        let ids = history + trailing + cards.map { ChatDeskCell.id(for: $0) }
        let actions = pullRequestActions
        ChatListView(control: scroll, source: ChatListSource(ids: ids, unanchored: [OlderHistoryCell.id], messageIDs: model.rowIDs) { index in
            if index < lead { return ChatListEntry(id: OlderHistoryCell.id, older) }
            let rowIndex = index - lead
            if rowIndex < rows.count {
                let row = rows[rowIndex]
                return ChatListEntry(id: row.id, ChatRowCell(row: rowView(row, source: source)))
            }
            if let status, rowIndex == rows.count {
                return ChatListEntry(id: PullRequestCell.id, PullRequestCell(state: status, actions: actions))
            }
            let footerIndex = rows.count + (status == nil ? 0 : 1)
            if rowIndex == footerIndex { return ChatListEntry(id: ChatListFooter.id, footer) }
            let card = cards[rowIndex - footerIndex - 1]
            return ChatListEntry(id: ChatDeskCell.id(for: card), ChatDeskCell(card: card, botName: model.bot.displayName) { choice in
                Task { await desk.decide(card.id, choice) }
            })
        }, extraBottomInset: ChatMetrics.composerClearance)
    }

    private var pullRequestState: PullRequestCardState? {
        let content = PullRequestCardContent.resolve(
            phase: pullRequests.phase, board: pullRequests.board, hadRequests: pullRequests.hadRequests,
            chatHasLinks: { PullRequestLinks.appear(in: model.timelineItems.lazy.compactMap(\.messageText)) }
        )
        return content.map {
            PullRequestCardState(
                content: $0, isLive: pullRequests.isLive, updatedAt: pullRequests.updatedAt, isDoneExpanded: pullRequests.isDoneExpanded
            )
        }
    }

    private var pullRequestActions: PullRequestCardActions {
        PullRequestCardActions(
            open: openPullRequest,
            toggleDone: { pullRequests.toggleDone() },
            retry: { Task { await pullRequests.load() } }
        )
    }

    private func rowView(_ row: ChatRow, source: ChatRowContextSource) -> ChatRowView {
        ChatRowView(row: row, context: source.context(for: row), model: model, openModelProviders: openModelProviders) { link in
            router.push(.botThread(BotThreadRoute(
                botName: model.bot.name,
                threadID: link.threadID,
                focusExchangeID: link.exchangeID,
                sourceRowID: row.id
            )))
        }
    }
}

private struct ChatRowCell: View, Equatable {
    let row: ChatRowView

    var body: some View {
        let _ = ChatOpenMetrics.rowBody() // swiftlint:disable:this redundant_discardable_let
        row.equatable().chatListRow()
    }
}

private struct OlderHistoryCell: View, Equatable {
    static let id = "chat.list.older"

    let state: OlderHistory
    let ink: Color
    let retry: () -> Void

    var body: some View {
        OlderHistoryRow(state: state, ink: ink, retry: retry)
            .chatListRow()
            .padding(.top, 8)
    }

    nonisolated static func == (lhs: Self, rhs: Self) -> Bool { lhs.state == rhs.state && lhs.ink == rhs.ink }
}

private struct PullRequestCell: View, Equatable {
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

private extension TranscriptItem {
    var messageText: String? {
        switch content {
        case .user(let text, _): text
        case .assistant(let text, _, _): text
        default: nil
        }
    }
}

private struct ChatDeskCell: View, Equatable {
    let card: ChatDeskCard
    let botName: String
    let decide: (ChatDeskChoice) -> Void

    static func id(for card: ChatDeskCard) -> String { "chat.list.desk.\(card.id)" }

    var body: some View {
        ChatDeskCardView(card: card, botName: botName, decide: decide)
            .padding(.top, ChatMetrics.senderSwitchGap)
            .frame(maxWidth: ChatDeskCardView.maxWidth)
            .frame(maxWidth: .infinity)
            .chatListRow()
    }

    nonisolated static func == (lhs: Self, rhs: Self) -> Bool { lhs.card == rhs.card && lhs.botName == rhs.botName }
}

private struct ChatListFooter: View, Equatable {
    static let id = "chat.list.footer"

    let connection: ChatConnectionState
    let isCatchingUp: Bool
    let connectionIsSlow: Bool
    let showsWorkingRow: Bool
    let workingStatus: String?
    let ink: Color
    let avatar: BotAvatarSpec

    var body: some View {
        VStack(spacing: 0) {
            if connectionIsSlow {
                connectionStatus
            }
            ChatWorkingSlot(isShown: showsWorkingRow) {
                ChatWorkingRow(status: workingStatus, ink: ink, avatar: avatar)
                    .padding(.top, ChatMetrics.senderSwitchGap)
            }
        }
        .chatListRow()
    }

    @ViewBuilder
    private var connectionStatus: some View {
        switch connection {
        case .reconnecting:
            ChatOfflineCard()
                .padding(.top, ChatMetrics.senderSwitchGap)
                .transition(.identity)
        case .connecting, .live:
            if isCatchingUp {
                ChatStatusLine(text: String(localized: "Checking for new messages…"), symbol: "clock")
                    .padding(.top, 12)
                    .accessibilityIdentifier("chatStatusLine")
            }
        }
    }
}

private struct ChatOpeningOverlay: View {
    let model: ChatModel
    let hidesIntro: Bool

    var body: some View {
        if model.isOpening {
            DelayedReveal(after: ChatLoading.delay) {
                ChatLoadingSkeleton()
                    .chatListRow()
                    .frame(maxHeight: .infinity, alignment: .top)
            }
        } else if model.rows.isEmpty, model.hasSession, !model.isRunning, !hidesIntro {
            NewChatIntro(bot: model.bot, mood: model.avatarMood, suggestion: Self.firstSuggestion) {
                model.send(Self.firstSuggestion)
            }
            .padding(.horizontal, ChatMetrics.edgeMargin)
        }
    }

    private static let firstSuggestion = String(localized: "Tell me about yourself")
}

private struct ChatJumpToNewest: View {
    let scroll: ChatListControl
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        ScrollToBottomButton(newCount: scroll.unseen) { scroll.jumpToBottom(animated: !reduceMotion) }
    }
}

private struct ChatAutoApproveBanner: View {
    let model: ChatModel

    var body: some View {
        AutoApproveBanner(sessionID: model.bot.conversationID)
    }
}
