import PalDesign
import PalKanban
import PalTransport
import SwiftUI

struct KanbanBoardView: View {
    let store: KanbanStore
    let board: String
    let close: (() -> Void)?
    var back: (() -> Void)?
    let picker: KanbanBoardPicker?

    @State private var filter = KanbanFilter()
    @State private var selected: String?
    #if os(iOS)
    @Environment(\.horizontalSizeClass) private var sizeClass
    #endif

    private var cache: KanbanBoardCache? { store.session.cache(board) }
    private var rows: [KanbanCardRow]? { store.visibleRows(board: board) }
    private var load: KanbanLoad { store.load(of: board) }

    private var showsColumns: Bool {
        #if os(macOS)
        return true
        #else
        return sizeClass == .regular
        #endif
    }

    var body: some View {
        page
            .refreshable { await store.refreshSnapshot(board: board) }
            .task(id: cache?.generation) { await store.prefetchDetails(board: board) }
            #if os(macOS)
            .macSheet(item: $selected, size: .wide) { taskID in
                KanbanCardView(store: store, board: board, taskID: taskID, mode: .panel, openCard: { selected = $0 }, back: { selected = nil })
            }
            #else
            .sheet(item: phoneCard) { card in
                KanbanCardSheet(store: store, board: board, taskID: card.id) { selected = nil }
            }
            #endif
    }

    @ViewBuilder
    private var page: some View {
        #if os(iOS)
        if !showsColumns {
            KanbanPhonePage(identifier: "kanbanBoard", close: close, picker: picker, filter: $filter, layout: loadedLayout) { content }
        } else {
            columnsPage
        }
        #else
        columnsPage
        #endif
    }

    private var columnsPage: some View {
        KanbanPage(title: KanbanPresentation.surfaceTitle, identifier: "kanbanBoard", back: back, close: close, scrolls: rows == nil, picker: picker) {
            content
        }
    }

    private var loadedLayout: KanbanBoardLayout? {
        rows.map { KanbanBoardLayout(rows: $0, filter: filter) }
    }

    #if os(iOS)
    private var phoneCard: Binding<KanbanCardSelection?> {
        Binding(
            get: { showsColumns ? nil : selected.map(KanbanCardSelection.init) },
            set: { selected = $0?.id }
        )
    }
    #endif

    @ViewBuilder
    private var content: some View {
        if let rows {
            loaded(rows)
        } else {
            switch load {
            case .idle, .loading, .ready:
                KanbanBoardSkeleton(wide: showsColumns)
            case .failed, .unreachable:
                failure
            default:
                KanbanUnavailable(load: load)
            }
        }
    }

    private var failure: some View {
        FailureCard(message: (load == .unreachable ? KanbanLoad.unreachable : KanbanLoad.failed).message ?? "", identifier: "kanbanBoardFailure") {
            Task { await store.refreshSnapshot(board: board) }
        }
    }

    private func loaded(_ rows: [KanbanCardRow]) -> some View {
        let layout = KanbanBoardLayout(rows: rows, filter: filter)
        return VStack(spacing: 0) {
            notice
            if rows.isEmpty {
                ContentUnavailableView {
                    Label("No cards yet", palIcon: "rectangle.split.3x1")
                } description: {
                    Text("Cards on this board appear here.")
                }
                    .accessibilityIdentifier("kanbanBoardEmpty")
            } else {
                if showsColumns { KanbanFilterBar(filter: $filter, layout: layout) }
                if layout.matchingCards == 0 {
                    noMatches
                } else if showsColumns {
                    wide(layout)
                } else {
                    #if os(iOS)
                    KanbanBoardList(layout: layout, open: { selected = $0 })
                    #endif
                }
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
    }

    @ViewBuilder
    private var notice: some View {
        if load == .unreachable || load == .failed, let message = load.message {
            HStack(spacing: 8) {
                PalIcon("wifi.exclamationmark", ink: .secondary)
                Text(message).fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 0)
            }
            .hermesText(.rowSubtitle)
            .foregroundStyle(PalTokens.textSecondary)
            .padding(.horizontal, PalMetrics.screenMargin)
            .padding(.vertical, 8)
            .accessibilityElement(children: .combine)
            .accessibilityIdentifier("kanbanBoardNotice")
        }
    }

    private var noMatches: some View {
        ContentUnavailableView {
            Label("No matching cards", palIcon: "line.3.horizontal.decrease.circle")
        } description: {
            Text("Try a different search or clear the filters.")
        } actions: {
            Button("Clear filters") { filter = KanbanFilter() }
        }
        .accessibilityIdentifier("kanbanNoMatches")
    }

    private func toggle(_ taskID: String) {
        selected = selected == taskID ? nil : taskID
    }

    private func wide(_ layout: KanbanBoardLayout) -> some View {
        HStack(spacing: 0) {
            KanbanColumns(layout: layout, selected: selected, open: toggle)
            #if os(iOS)
            if let selected {
                Divider()
                KanbanCardView(
                    store: store, board: board, taskID: selected, mode: .pane,
                    openCard: { self.selected = $0 }, back: { self.selected = nil }
                )
                .frame(width: 360)
            }
            #endif
        }
    }
}

struct KanbanCardSelection: Identifiable {
    let id: String
}

struct KanbanBoardSkeleton: View {
    let wide: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            if wide {
                HStack(alignment: .top, spacing: KanbanBoardMetrics.columnGap) {
                    ForEach(0..<4, id: \.self) { _ in column }
                }
            } else {
                ForEach(0..<2, id: \.self) { _ in section }
            }
            DelayedReveal(after: .milliseconds(300)) {
                HStack(spacing: 8) {
                    ProgressView().controlSize(.small)
                    Text("Loading cards")
                        .hermesText(.rowSubtitle)
                        .foregroundStyle(PalTokens.textSecondary)
                }
                .frame(maxWidth: .infinity)
            }
        }
        .padding(.horizontal, PalMetrics.screenMargin)
        .padding(.top, 12)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(Text("Loading cards"))
        .accessibilityIdentifier("kanbanBoardLoading")
    }

    private func bar(_ width: CGFloat?, height: CGFloat = 10) -> some View {
        RoundedRectangle(cornerRadius: height / 2, style: .continuous)
            .fill(PalTokens.textSecondary.opacity(0.12))
            .frame(maxWidth: width, minHeight: height, maxHeight: height)
    }

    private var column: some View {
        VStack(alignment: .leading, spacing: 8) {
            bar(72)
            ForEach(0..<3, id: \.self) { _ in
                VStack(alignment: .leading, spacing: 8) {
                    bar(nil)
                    bar(110)
                    bar(70, height: 8)
                }
                .padding(12)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(PalTokens.elevated, in: RoundedRectangle(cornerRadius: PalMetrics.cardRadius, style: .continuous))
                .overlay(RoundedRectangle(cornerRadius: PalMetrics.cardRadius, style: .continuous).strokeBorder(PalTokens.borderStrong, lineWidth: 0.5))
            }
        }
        .frame(maxWidth: .infinity, alignment: .topLeading)
    }

    private var section: some View {
        VStack(alignment: .leading, spacing: 8) {
            bar(90).padding(.leading, PalMetrics.rowInset)
            VStack(alignment: .leading, spacing: 18) {
                ForEach(0..<2, id: \.self) { _ in
                    HStack(alignment: .top, spacing: 12) {
                        Circle().fill(PalTokens.textSecondary.opacity(0.12)).frame(width: 28, height: 28)
                        VStack(alignment: .leading, spacing: 8) {
                            bar(nil, height: 12)
                            bar(140)
                        }
                    }
                }
            }
            .padding(PalMetrics.rowInset)
            .background(PalTokens.elevated, in: RoundedRectangle(cornerRadius: KanbanBoardMetrics.listRadius, style: .continuous))
        }
    }
}

enum KanbanBoardMetrics {
    static let columnGap: CGFloat = 12
    static let columnMinWidth: CGFloat = 200
    static let listRadius: CGFloat = 26
}
