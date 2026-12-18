import PalChat
import PalDesign
import SwiftUI

struct SlashMenuPresentation {
    let items: [SlashItem]
    let query: String
    let selection: SlashItem.ID?
    let pick: (SlashItem) -> Void
    let composer: Anchor<CGRect>
}

struct SlashMenuKey: PreferenceKey {
    static var defaultValue: SlashMenuPresentation? { nil }
    static func reduce(value: inout SlashMenuPresentation?, nextValue: () -> SlashMenuPresentation?) {
        value = nextValue() ?? value
    }
}

extension View {
    /// The menu is drawn here, over the whole screen, because the bottom bar hosting the composer swallows touches outside its own bounds.
    func slashMenuOverlay() -> some View {
        overlayPreferenceValue(SlashMenuKey.self) { presentation in
            GeometryReader { proxy in
                if let presentation {
                    let composer = proxy[presentation.composer]
                    SlashMenu(items: presentation.items, query: presentation.query, selection: presentation.selection, pick: presentation.pick)
                        .frame(width: composer.width, height: max(composer.minY - 8, 0), alignment: .bottom)
                        .offset(x: composer.minX)
                }
            }
        }
        .mentionMenuOverlay()
    }
}

struct SlashMenu: View {
    let items: [SlashItem]
    let query: String
    let selection: SlashItem.ID?
    let pick: (SlashItem) -> Void

    @Environment(\.horizontalSizeClass) private var sizeClass
    @State private var detailID: SlashItem.ID?
    @State private var hoverTask: Task<Void, Never>?

    private var isCompact: Bool { sizeClass == .compact }
    private var detail: SlashItem? { items.first { $0.id == detailID } }

    var body: some View {
        PalGlassContainer {
            VStack(spacing: 0) {
                if items.isEmpty {
                    Text("No skills match")
                        .font(.ramp(iOS: .subheadline, mac: .body))
                        .foregroundStyle(PalTokens.textTertiary)
                        .frame(maxWidth: .infinity)
                        .padding(.horizontal, 12)
                        .padding(.vertical, 14)
                        .accessibilityIdentifier("slashPickerEmpty")
                } else {
                    list
                }
                if !isCompact { KeyHints() }
            }
            .padding(6)
            .palGlass(RoundedRectangle(cornerRadius: 16, style: .continuous), interactive: false)
            .overlay(alignment: .top) { Color.clear.frame(height: 0).overlay(alignment: .bottom) { detailCard.padding(.bottom, 6) } }
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("slashPicker")
        .onChange(of: query) { _, _ in hideDetail() }
        .onChange(of: selection) { _, _ in hideDetail() }
        .onDisappear { hideDetail() }
    }

    private var list: some View {
        ScrollViewReader { proxy in
            ScrollView {
                LazyVStack(spacing: 0) {
                    ForEach(items) { item in
                        row(item)
                    }
                }
            }
            .frame(maxHeight: 258)
            .fixedSize(horizontal: false, vertical: true)
            .scrollBounceBehavior(.basedOnSize)
            .palSoftScrollEdge(for: .bottom)
            .onScrollPhaseChange { _, phase in
                if phase != .idle { hideDetail() }
            }
            .onChange(of: selection) { _, id in
                if let id { proxy.scrollTo(id) }
            }
        }
    }

    private func row(_ item: SlashItem) -> some View {
        SlashRow(item: item, isSelected: item.id == selection, isCompact: isCompact)
            .id(item.id)
            .onTapGesture { pick(item) }
            .onHover { hovering in hover(item, hovering) }
            .accessibilityAddTraits(.isButton)
            .iOSOnly { $0.onLongPressGesture(minimumDuration: 0.45) { detailID = item.id } }
            .accessibilityIdentifier("slashItem-\(item.id)")
    }

    @ViewBuilder
    private var detailCard: some View {
        if let detail, !detail.description.isEmpty {
            Text(detail.description)
                .font(.ramp(iOS: .subheadline, mac: .body))
                .foregroundStyle(PalTokens.textPrimary)
                .padding(.horizontal, 16)
                .padding(.vertical, 14)
                .frame(maxWidth: 320, alignment: .leading)
                .fixedSize(horizontal: false, vertical: true)
                .palGlass(RoundedRectangle(cornerRadius: 16, style: .continuous), interactive: false)
                .allowsHitTesting(false)
                .accessibilityIdentifier("slashDetail")
        }
    }

    private func hover(_ item: SlashItem, _ hovering: Bool) {
        #if os(macOS)
        hoverTask?.cancel()
        guard hovering else { return hideDetail() }
        hoverTask = Task {
            try? await Task.sleep(for: .milliseconds(350))
            guard !Task.isCancelled else { return }
            detailID = item.id
        }
        #endif
    }

    private func hideDetail() {
        hoverTask?.cancel()
        if detailID != nil { detailID = nil }
    }
}

private struct SlashRow: View {
    let item: SlashItem
    let isSelected: Bool
    let isCompact: Bool

    @State private var hovering = false

    var body: some View {
        Group {
            if isCompact {
                HStack(spacing: 12) {
                    VStack(alignment: .leading, spacing: 1) {
                        name
                        description.font(.ramp(iOS: .footnote, mac: .body))
                    }
                    Spacer(minLength: 0)
                    SlashSourceTag(source: item.source, isSelected: isSelected)
                }
                .padding(.vertical, 5)
                .frame(minHeight: 52)
            } else {
                HStack(spacing: 12) {
                    name.layoutPriority(1)
                    description.frame(maxWidth: .infinity, alignment: .leading)
                    SlashSourceTag(source: item.source, isSelected: isSelected)
                }
                .frame(minHeight: PlatformVariant.pick(mac: 30, iOS: 44))
            }
        }
        .padding(.horizontal, 10)
        .background(rowFill, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
        .contentShape(Rectangle())
        .onHover { hovering = $0 }
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(isSelected ? .isSelected : [])
    }

    private var rowFill: Color {
        isSelected ? PalTokens.selected : (hovering ? PalTokens.hover : .clear)
    }

    private var name: some View {
        (Text("/skill:").foregroundStyle(PalTokens.textSecondary)
            + Text(item.name).fontWeight(.medium).foregroundStyle(PalTokens.textPrimary))
            .font(.body)
            .lineLimit(1)
            .truncationMode(.tail)
    }

    private var description: some View {
        Text(item.description)
            .font(.ramp(iOS: .subheadline, mac: .body))
            .foregroundStyle(PalTokens.textSecondary)
            .lineLimit(1)
            .truncationMode(.tail)
    }

}

private struct SlashSourceTag: View {
    let source: SlashItem.Source?
    let isSelected: Bool

    var body: some View {
        if let source {
            HStack(spacing: 6) {
                PalIcon(source == .plugin ? "square.grid.2x2" : "sparkles", ink: .secondary)
                    .font(.ramp(iOS: .caption, mac: .callout))
                Text(source == .plugin ? "Plugin" : "Built-in")
                    .font(.ramp(iOS: .footnote, mac: .body))
                    .foregroundStyle(PalTokens.textPrimary)
            }
            .padding(.leading, 6)
            .padding(.trailing, 8)
            .padding(.vertical, 3)
            .background(isSelected ? PalTokens.selected : PalTokens.chipFill, in: RoundedRectangle(cornerRadius: 8, style: .continuous))
            .fixedSize()
        }
    }
}

struct KeyHints: View {
    var hints: [(key: String, title: LocalizedStringKey)] = [
        (key: "↑↓", title: "Move"), (key: "⏎", title: "Insert"), (key: "⇥", title: "Complete"), (key: "esc", title: "Close"),
    ]

    var body: some View {
        HStack(spacing: 14) {
            ForEach(hints, id: \.key) { hint($0.key, $0.title) }
            Spacer(minLength: 0)
        }
        .font(.ramp(iOS: .caption, mac: .subheadline))
        .foregroundStyle(PalTokens.textTertiary)
        .padding(.horizontal, 10)
        .padding(.top, 8)
        .padding(.bottom, 4)
        .accessibilityHidden(true)
    }

    private func hint(_ key: String, _ title: LocalizedStringKey) -> some View {
        HStack(spacing: 4) {
            Text(key)
                .fontWeight(.medium)
                .foregroundStyle(PalTokens.textSecondary)
                .padding(.horizontal, 6)
                .padding(.vertical, 1)
                .background(PalTokens.chipFill, in: RoundedRectangle(cornerRadius: 5, style: .continuous))
            Text(title)
        }
    }
}
