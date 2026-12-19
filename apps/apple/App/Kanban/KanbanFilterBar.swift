import PalDesign
import PalKanban
import SwiftUI

struct KanbanFilterBar: View {
    @Binding var filter: KanbanFilter
    let layout: KanbanBoardLayout

    @Environment(\.kanbanRoster) private var roster

    var body: some View {
        ScrollView(.horizontal) {
            HStack(spacing: 8) {
                searchField.frame(width: 220)
                if layout.bots.count > 1 || filter.bot != nil {
                    menu(String(localized: "All bots"), identifier: "kanbanFilterBot", selection: $filter.bot, options: roster.names.sorted(layout.bots)) {
                        roster.names.name(for: $0) ?? $0
                    }
                }
                if layout.projects.count > 1 || filter.project != nil {
                    menu(String(localized: "All projects"), identifier: "kanbanFilterProject", selection: $filter.project, options: layout.projects) { $0 }
                }
                menu(String(localized: "All states"), identifier: "kanbanFilterState", selection: $filter.column, options: KanbanColumn.allCases) { $0.title }
                if filter.isActive {
                    Button(String(localized: "Clear")) { filter = KanbanFilter() }
                        .buttonStyle(.plain)
                        .hermesText(.chip)
                        .foregroundStyle(PalTokens.textSecondary)
                        .accessibilityIdentifier("kanbanFilterClear")
                }
            }
            .padding(.horizontal, PalMetrics.screenMargin)
        }
        .scrollIndicators(.hidden)
        .padding(.top, 4)
        .padding(.bottom, 12)
    }

    private var searchField: some View {
        HStack(spacing: 8) {
            PalIcon("magnifyingglass", ink: .secondary)
                .font(.ramp(iOS: .footnote, mac: .body))
                .accessibilityHidden(true)
            PalTextField("", text: $filter.text, prompt: Text("Search cards"))
                .hermesText(.chip)
                .foregroundStyle(PalTokens.textPrimary)
                .autocorrectionDisabled()
                #if os(macOS)
                .onKeyPress(.escape) {
                    guard !filter.text.isEmpty else { return .ignored }
                    filter.text = ""
                    return .handled
                }
                #endif
                .accessibilityLabel(Text("Search cards"))
                .accessibilityIdentifier("kanbanSearch")
            if !filter.text.isEmpty {
                Button { filter.text = "" } label: {
                    PalIcon("xmark.circle.fill", ink: .secondary)
                }
                .buttonStyle(.plain)
                .accessibilityLabel(Text("Clear search"))
                .accessibilityIdentifier("kanbanSearch-clear")
            }
        }
        .padding(.horizontal, 10)
        .frame(minHeight: KanbanFilterMetrics.controlHeight)
        .background(PalTokens.control, in: RoundedRectangle(cornerRadius: KanbanFilterMetrics.radius, style: .continuous))
    }

    private func menu<Value: Hashable>(
        _ title: String, identifier: String, selection: Binding<Value?>, options: [Value], label: @escaping (Value) -> String
    ) -> some View {
        let isSet = selection.wrappedValue != nil
        return Menu {
            Picker(title, selection: selection) {
                Text(title).tag(Value?.none)
                ForEach(options, id: \.self) { option in
                    Text(label(option)).tag(Value?.some(option))
                }
            }
        } label: {
            HStack(spacing: 6) {
                Text(selection.wrappedValue.map(label) ?? title).lineLimit(1)
                PalIcon("chevron.up.chevron.down").font(.ramp(iOS: .caption2, mac: .caption2, weight: .semibold))
            }
            .hermesText(.chip)
            .foregroundStyle(PalTokens.textPrimary)
            .padding(.horizontal, 10)
            .frame(minHeight: KanbanFilterMetrics.controlHeight)
            .background(isSet ? PalTokens.selected : PalTokens.control, in: RoundedRectangle(cornerRadius: KanbanFilterMetrics.radius, style: .continuous))
            .contentShape(RoundedRectangle(cornerRadius: KanbanFilterMetrics.radius, style: .continuous))
        }
        .menuStyle(.borderlessButton)
        .menuIndicator(.hidden)
        .fixedSize()
        .accessibilityIdentifier(identifier)
    }
}

enum KanbanFilterMetrics {
    #if os(macOS)
    static let controlHeight: CGFloat = 28
    static let radius: CGFloat = 8
    #else
    static let controlHeight: CGFloat = 36
    static let radius: CGFloat = 10
    #endif
}
