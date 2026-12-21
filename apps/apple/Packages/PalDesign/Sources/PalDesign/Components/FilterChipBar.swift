import SwiftUI

public struct FilterChipItem<ID: Hashable & Sendable>: Identifiable, Sendable {
    public let id: ID
    public let title: String

    public init(id: ID, title: String) {
        self.id = id
        self.title = title
    }
}

public struct FilterChipBar<ID: Hashable & Sendable>: View {
    public let items: [FilterChipItem<ID>]
    @Binding public var selection: ID
    public let accessibilityIdentifier: String
    public let contentMargin: CGFloat

    @Environment(\.hermesTheme) private var theme

    public init(items: [FilterChipItem<ID>], selection: Binding<ID>, accessibilityIdentifier: String, contentMargin: CGFloat = 22) {
        self.items = items
        _selection = selection
        self.accessibilityIdentifier = accessibilityIdentifier
        self.contentMargin = contentMargin
    }

    public var body: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: PalMetrics.chipSpacing) {
                ForEach(items) { item in
                    chip(item)
                }
            }
        }
        .contentMargins(.horizontal, contentMargin, for: .scrollContent)
        .palHorizontalEdgeFade()
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier(accessibilityIdentifier)
    }

    private func chip(_ item: FilterChipItem<ID>) -> some View {
        FilterChip(title: item.title, isSelected: item.id == selection, accessibilityIdentifier: "\(accessibilityIdentifier)-\(item.id)") {
            selection = item.id
        }
    }
}

public enum FilterChipSelection: Sendable, Equatable {
    case filled
    case ringed
}

public struct FilterChipLabel: View {
    public let title: String
    public let isSelected: Bool
    public let trailingSymbol: String?
    public let selection: FilterChipSelection
    public let isCompact: Bool

    @Environment(\.hermesTheme) private var theme

    public init(
        title: String, isSelected: Bool, trailingSymbol: String? = nil, selection: FilterChipSelection = .filled, isCompact: Bool = false
    ) {
        self.title = title
        self.isSelected = isSelected
        self.trailingSymbol = trailingSymbol
        self.selection = selection
        self.isCompact = isCompact
    }

    private var isFilled: Bool { isSelected && selection == .filled }

    private var fill: Color {
        if isFilled { return Color(theme.palette.chipSelectedFill) }
        if isSelected { return PalTokens.elevated }
        return Color(theme.palette.chipFill)
    }

    public var body: some View {
        let ink = isFilled ? Color(theme.palette.chipSelectedText) : Color(theme.palette.chipText)
        HStack(spacing: 6) {
            Text(title)
                .hermesText(.chip)
                .fontWeight(isSelected && selection == .ringed ? .semibold : nil)
            if let trailingSymbol {
                PalIcon(trailingSymbol, ink: isFilled ? .onInverseFill : .primary)
                    .font(.ramp(iOS: .caption2, mac: .caption, weight: .semibold))
                    .accessibilityHidden(true)
            }
        }
        .foregroundStyle(ink)
        .padding(.horizontal, PalMetrics.chipHorizontalPadding)
        .frame(minHeight: isCompact ? PalMetrics.chipCompactHeight : PalMetrics.chipHeight)
        .background(fill, in: Capsule())
        .overlay {
            if isSelected, selection == .ringed {
                Capsule().strokeBorder(PalTokens.textPrimary, lineWidth: 1.5)
            }
        }
        .contentShape(Capsule())
    }
}

public struct FilterChip: View {
    public let title: String
    public let isSelected: Bool
    public let accessibilityIdentifier: String
    public let selection: FilterChipSelection
    public let isCompact: Bool
    public let action: () -> Void

    public init(
        title: String, isSelected: Bool, selection: FilterChipSelection = .filled, isCompact: Bool = false,
        accessibilityIdentifier: String, action: @escaping () -> Void
    ) {
        self.title = title
        self.isSelected = isSelected
        self.selection = selection
        self.isCompact = isCompact
        self.accessibilityIdentifier = accessibilityIdentifier
        self.action = action
    }

    public var body: some View {
        Button(action: action) {
            FilterChipLabel(title: title, isSelected: isSelected, selection: selection, isCompact: isCompact)
        }
        .buttonStyle(.plain)
        .accessibilityAddTraits(isSelected ? .isSelected : [])
        .accessibilityIdentifier(accessibilityIdentifier)
    }
}
