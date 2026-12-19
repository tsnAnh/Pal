import PalDesign
import PalKanban
import PalTransport
import SwiftUI

extension KanbanCardView {
    @ViewBuilder
    var chrome: some View {
        switch mode {
        case .sheet: sheetChrome
        case .pane: paneChrome
        case .panel: panelChrome
        }
    }

    private var scrolling: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: PalMetrics.cardGap) { content }
                .padding(.top, 4)
                .padding(.bottom, 32)
        }
        .scrollIndicators(.hidden)
        .environment(\.groupedCardDividers, true)
    }

    @ViewBuilder
    private var sheetChrome: some View {
        #if os(iOS)
        KanbanCardSheetChrome(close: back) { scrolling }
        #endif
    }

    private var paneChrome: some View {
        SheetChrome(
            surface: .canvas,
            headerStyle: .toolbarRow,
            escapes: false,
            accessibilityIdentifier: "kanbanCard",
            leadingAccessibilityIdentifier: "kanbanCard-close",
            onLeading: back
        ) {
            scrolling
        }
        .frame(maxHeight: .infinity, alignment: .top)
    }

    private var panelChrome: some View {
        SheetChrome(
            title: String(localized: "Card"),
            surface: .canvas,
            accessibilityIdentifier: "kanbanCard",
            leadingAccessibilityIdentifier: "kanbanCard-close",
            onLeading: back,
            trailing: {
                if let detail { KanbanCardStatusChip(card: detail.card, prefix: false) }
            },
            content: { scrolling }
        )
    }

    @ViewBuilder
    func sections(_ detail: KanbanCardDetail) -> some View {
        let row = cardRow(detail)
        header(row)
        ticket(KanbanBody.parse(detail.body, title: row.displayTitle))
        facts(detail, row: row)
        activity(detail)
        evidence(detail)
        text("Result", detail.result, identifier: "kanbanResult")
        runs(detail)
        ciAcceptance(detail)
        outcome(detail)
        earlierProofs(detail)
        links("Prerequisites", detail.prerequisites, identifier: "kanbanPrerequisites")
        links("Dependents", detail.dependents, identifier: "kanbanDependents")
    }

    func panelSections(_ detail: KanbanCardDetail) -> some View {
        let row = cardRow(detail)
        return HStack(alignment: .top, spacing: 0) {
            VStack(alignment: .leading, spacing: PalMetrics.cardGap) {
                header(row)
                ticket(KanbanBody.parse(detail.body, title: row.displayTitle))
                text("Result", detail.result, identifier: "kanbanResult")
                activity(detail)
                evidence(detail)
                runs(detail)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            VStack(alignment: .leading, spacing: PalMetrics.cardGap) {
                facts(detail, row: row)
                outcome(detail)
                ciAcceptance(detail)
                earlierProofs(detail)
                links("Prerequisites", detail.prerequisites, identifier: "kanbanPrerequisites")
                links("Dependents", detail.dependents, identifier: "kanbanDependents")
            }
            .frame(width: KanbanCardMetrics.panelSideWidth, alignment: .leading)
        }
    }

    private func header(_ row: KanbanCardRow) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            if mode == .sheet { KanbanCardStatusChip(card: row.card, prefix: true) }
            Text(row.displayTitle)
                .font(.ramp(iOS: .title2, mac: .title3, weight: .semibold))
                .foregroundStyle(PalTokens.textPrimary)
                .multilineTextAlignment(.leading)
                .fixedSize(horizontal: false, vertical: true)
                .textSelection(.enabled)
                .accessibilityAddTraits(.isHeader)
            KanbanBadges(row: row)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.horizontal, PalMetrics.screenMargin)
    }
}

enum KanbanCardMetrics {
    static let panelSideWidth: CGFloat = 260
}

struct KanbanCardStatusChip: View {
    let card: KanbanCard
    let prefix: Bool

    @Environment(\.hermesTheme) private var theme

    private var running: Bool { KanbanColumn(status: card.status) == .inProgress }

    var body: some View {
        HStack(spacing: 5) {
            if running {
                Circle().fill(Color(theme.palette.workingDot)).frame(width: 6, height: 6)
            }
            Text(text).lineLimit(1)
        }
        .hermesText(.footnoteCaption)
        .fontWeight(.medium)
        .foregroundStyle(PalTokens.textSecondary)
        .kanbanChipFrame(.tile, tileHeight: 22)
        .background(PalTokens.chipFill, in: Capsule())
        .accessibilityIdentifier("kanbanCardStatus")
    }

    private var text: String {
        let status = running && !prefix ? String(localized: "Running") : KanbanPresentation.statusTitle(card.status)
        return prefix ? String(localized: "Card · \(status)") : status
    }
}

#if os(iOS)
struct KanbanCardSheetChrome<Content: View>: View {
    let close: () -> Void
    @ViewBuilder let content: Content

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        content
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
            .palScreenBackground(Color(theme.palette.sheetBackground))
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    SheetCloseButton(accessibilityIdentifier: "kanbanCard-close", action: close)
                }
            }
            .accessibilityElement(children: .contain)
            .accessibilityIdentifier("kanbanCard")
    }
}

struct KanbanCardSheet: View {
    let store: KanbanStore
    let board: String
    let taskID: String
    let close: () -> Void

    @State private var path: [String] = []

    var body: some View {
        NavigationStack(path: $path) {
            card(taskID)
                .navigationDestination(for: String.self) { card($0) }
        }
        .presentationDetents([.medium, .large])
        .presentationDragIndicator(.visible)
    }

    private func card(_ id: String) -> some View {
        KanbanCardView(store: store, board: board, taskID: id, mode: .sheet, openCard: { path.append($0) }, back: close)
    }
}
#endif
