import SwiftUI

public struct GroupedCard<Content: View>: View {
    public let accessibilityIdentifier: String
    private let content: Content

    @Environment(\.hermesTheme) private var theme
    @Environment(\.groupedCardDividers) private var showsDividers
    @Environment(\.groupedCardStyle) private var style

    public init(
        accessibilityIdentifier: String,
        @ViewBuilder content: () -> Content
    ) {
        self.accessibilityIdentifier = accessibilityIdentifier
        self.content = content()
    }

    public var body: some View {
        let shape = RoundedRectangle(cornerRadius: style.radius, style: .continuous)
        VStack(spacing: 0) {
            Group(subviews: content) { rows in
                ForEach(rows) { row in
                    if showsDividers, row.id != rows.first?.id {
                        Rectangle()
                            .fill(Color(theme.palette.separator))
                            .frame(height: PalMetrics.separatorThickness)
                            .padding(.horizontal, PalMetrics.rowInset)
                            .accessibilityHidden(true)
                    }
                    row
                }
            }
        }
            .padding(.vertical, style.verticalPadding)
            .background(Color(theme.palette.groupedCard), in: shape)
            .overlay(shape.strokeBorder(Color(theme.palette.cardStroke).opacity(style.strokeOpacity), lineWidth: PalMetrics.separatorThickness))
            .clipShape(shape)
            .padding(.horizontal, style.margin)
            .accessibilityElement(children: .contain)
            .accessibilityIdentifier(accessibilityIdentifier)
    }
}

public enum GroupedCardStyle: Sendable {
    case standard
    case insetGrouped

    public var radius: CGFloat {
        switch self {
        case .standard: PalMetrics.cardRadius
        case .insetGrouped: PalMetrics.insetGroupRadius
        }
    }

    public var margin: CGFloat {
        switch self {
        case .standard: PalMetrics.screenMargin
        case .insetGrouped: PalMetrics.insetGroupMargin
        }
    }

    public var rowMinimumHeight: CGFloat {
        switch self {
        case .standard: PalMetrics.rowMinimumHeight
        case .insetGrouped: PalMetrics.insetGroupRowHeight
        }
    }

    var verticalPadding: CGFloat {
        switch self {
        case .standard: 6
        case .insetGrouped: 0
        }
    }

    var strokeOpacity: Double {
        switch self {
        case .standard: 1
        case .insetGrouped: 0
        }
    }
}

extension EnvironmentValues {
    @Entry public var groupedCardDividers = false
    @Entry public var groupedCardStyle = GroupedCardStyle.standard
}

public struct SectionCaption: View {
    public let text: String
    public let accessibilityIdentifier: String

    @Environment(\.hermesTheme) private var theme
    @Environment(\.groupedCardStyle) private var style

    public init(_ text: String, accessibilityIdentifier: String) {
        self.text = text
        self.accessibilityIdentifier = accessibilityIdentifier
    }

    public var body: some View {
        Text(text)
            .hermesText(.sectionCaption)
            .foregroundStyle(Color(theme.palette.sectionCaption))
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, style.margin + PalMetrics.rowInset)
            .accessibilityIdentifier(accessibilityIdentifier)
    }
}
