#if os(iOS)
import PalDesign
import PalKanban
import SwiftUI

struct KanbanPhonePage<Content: View>: View {
    let identifier: String
    let close: (() -> Void)?
    let picker: KanbanBoardPicker?
    @Binding var filter: KanbanFilter
    let layout: KanbanBoardLayout?
    @ViewBuilder let content: Content

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        content
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
            .palScreenBackground(Color(theme.palette.sheetBackground))
            .navigationTitle(KanbanPresentation.surfaceTitle)
            .navigationBarTitleDisplayMode(.large)
            .toolbar {
                if let close {
                    ToolbarItem(placement: .topBarLeading) {
                        SheetCloseButton(accessibilityIdentifier: "\(identifier)-close", action: close)
                    }
                }
                if let picker {
                    ToolbarItem(placement: .principal) { picker }
                }
                if let layout, layout.totalCards > 0 {
                    ToolbarItem(placement: .topBarTrailing) { KanbanFilterMenu(filter: $filter, layout: layout) }
                }
            }
            .safeAreaInset(edge: .bottom) {
                if let layout, layout.totalCards > 0 {
                    FloatingSearchBar(
                        text: $filter.text, prompt: String(localized: "Search cards"),
                        accessibilityLabel: String(localized: "Search cards"), accessibilityIdentifier: "kanbanSearch"
                    )
                    .padding(.horizontal, PalMetrics.screenMargin)
                    .padding(.bottom, 8)
                }
            }
            .accessibilityElement(children: .contain)
            .accessibilityIdentifier(identifier)
    }
}

struct KanbanFilterMenu: View {
    @Binding var filter: KanbanFilter
    let layout: KanbanBoardLayout

    @Environment(\.kanbanRoster) private var roster

    var body: some View {
        Menu {
            if layout.bots.count > 1 || filter.bot != nil {
                Picker(String(localized: "Bot"), selection: $filter.bot) {
                    Text("All bots").tag(String?.none)
                    ForEach(roster.names.sorted(layout.bots), id: \.self) { handle in
                        Text(roster.names.name(for: handle) ?? handle).tag(String?.some(handle))
                    }
                }
                .pickerStyle(.menu)
            }
            Picker(String(localized: "State"), selection: $filter.column) {
                Text("All states").tag(KanbanColumn?.none)
                ForEach(KanbanColumn.allCases, id: \.self) { Text($0.title).tag(KanbanColumn?.some($0)) }
            }
            .pickerStyle(.menu)
            .accessibilityIdentifier("kanbanFilterState")
            if layout.projects.count > 1 || filter.project != nil {
                Picker(String(localized: "Project"), selection: $filter.project) {
                    Text("All projects").tag(String?.none)
                    ForEach(layout.projects, id: \.self) { Text($0).tag(String?.some($0)) }
                }
                .pickerStyle(.menu)
            }
            if filter.isActive {
                Button(String(localized: "Clear filters"), role: .destructive) { filter = KanbanFilter() }
                    .accessibilityIdentifier("kanbanFilterClear")
            }
        } label: {
            PalIcon(filter.isActive ? "line.3.horizontal.decrease.circle.fill" : "line.3.horizontal.decrease")
        }
        .accessibilityLabel(Text("Filter"))
        .accessibilityIdentifier("kanbanFilter")
    }
}

struct KanbanBoardList: View {
    static let order: [KanbanColumn] = [.inProgress, .blocked, .ready, .review, .backlog, .done]

    let layout: KanbanBoardLayout
    let open: (String) -> Void

    private var columns: [KanbanColumnLayout] {
        layout.columns.sorted { (Self.order.firstIndex(of: $0.column) ?? 0) < (Self.order.firstIndex(of: $1.column) ?? 0) }
    }

    var body: some View {
        ScrollView {
            LazyVStack(alignment: .leading, spacing: PalMetrics.cardGap) {
                ForEach(columns) { column in section(column) }
            }
            .padding(.top, 4)
            .padding(.bottom, 24)
        }
        .scrollDismissesKeyboard(.interactively)
        .environment(\.groupedCardDividers, true)
    }

    private func section(_ column: KanbanColumnLayout) -> some View {
        VStack(alignment: .leading, spacing: PalMetrics.captionToCardGap) {
            HStack(spacing: 6) {
                Text(column.column.title)
                Text("\(column.rows.count)").monospacedDigit().foregroundStyle(PalTokens.textTertiary)
            }
            .hermesText(.sectionCaption)
            .foregroundStyle(PalTokens.textSecondary)
            .padding(.horizontal, PalMetrics.screenMargin + PalMetrics.rowInset)
            .accessibilityElement(children: .combine)
            .accessibilityAddTraits(.isHeader)
            .accessibilityIdentifier("kanbanColumnHeader-\(column.column.id)")
            GroupedCard(accessibilityIdentifier: "kanbanColumn-\(column.column.id)") {
                if column.rows.isEmpty {
                    Text(column.total == 0 ? String(localized: "No cards") : String(localized: "No matches"))
                        .hermesText(.rowTitle)
                        .foregroundStyle(PalTokens.textTertiary)
                        .frame(maxWidth: .infinity, minHeight: PalMetrics.rowMinimumHeight)
                } else {
                    ForEach(column.rows) { row in
                        KanbanListRow(row: row) { open(row.card.taskID) }
                    }
                }
            }
        }
    }
}

struct KanbanListRow: View {
    let row: KanbanCardRow
    let action: () -> Void

    @Environment(\.kanbanRoster) private var roster
    @Environment(\.hermesTheme) private var theme
    @ScaledMetric(relativeTo: .headline) private var avatar: CGFloat = 28

    var body: some View {
        Button(action: action) {
            HStack(alignment: .top, spacing: 12) {
                if let handle = row.bot {
                    BotAvatarView(spec: roster.spec(handle), size: avatar * 1.15, animated: false)
                        .frame(width: avatar, height: avatar)
                } else {
                    Color.clear.frame(width: avatar, height: avatar)
                }
                VStack(alignment: .leading, spacing: 3) {
                    Text(row.displayTitle)
                        .font(.headline)
                        .foregroundStyle(row.column == .done ? PalTokens.textSecondary : PalTokens.textPrimary)
                        .multilineTextAlignment(.leading)
                        .lineLimit(2)
                    detail
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            .padding(.horizontal, PalMetrics.rowInset)
            .padding(.vertical, 12)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(Text(KanbanCardSpeech.label(row, roster: roster)))
        .accessibilityIdentifier("kanbanCard-\(row.card.taskID)")
    }

    private var detail: some View {
        HStack(alignment: .firstTextBaseline, spacing: 5) {
            if row.column == .inProgress {
                Circle().fill(Color(theme.palette.workingDot)).frame(width: 7, height: 7)
            }
            Text(detailLine(now: .now)).lineLimit(2)
        }
        .font(.subheadline)
        .foregroundStyle(PalTokens.textSecondary)
    }

    private func detailLine(now: Date) -> String {
        var parts: [String] = []
        if row.column == .inProgress { parts.append(String(localized: "Running")) }
        if row.column == .blocked, let kind = row.card.blockKind, !kind.isEmpty { parts.append(kind) }
        if let name = roster.names.name(for: row.bot) { parts.append(name) }
        if let pullRequest = row.pullRequest { parts.append("\(pullRequest.numberText) \(pullRequest.stateTitle)") }
        if let age = KanbanPresentation.age(since: KanbanPresentation.ageSource(row.card), now: now) { parts.append(age) }
        return parts.joined(separator: " · ")
    }
}
#endif
