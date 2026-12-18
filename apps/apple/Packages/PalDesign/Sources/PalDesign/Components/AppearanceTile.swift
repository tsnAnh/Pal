import SwiftUI

public struct AppearanceTile: View {
    public let title: String
    public let isSelected: Bool
    public let accessibilityIdentifier: String
    public let action: () -> Void
    private let icon: AppearanceTileIcon

    @Environment(\.hermesTheme) private var theme

    public init(
        title: String,
        icon: AppearanceTileIcon,
        isSelected: Bool,
        accessibilityIdentifier: String,
        action: @escaping () -> Void
    ) {
        self.title = title
        self.icon = icon
        self.isSelected = isSelected
        self.accessibilityIdentifier = accessibilityIdentifier
        self.action = action
    }

    public var body: some View {
        let shape = RoundedRectangle(cornerRadius: PalMetrics.cardRadius, style: .continuous)
        Button(action: action) {
            VStack(spacing: 10) {
                icon.glyph(ink: isSelected ? .primary : .secondary)
                    .foregroundStyle(Color(isSelected ? theme.palette.textPrimary : theme.palette.textSecondary))
                    .frame(maxWidth: .infinity)
                    .frame(height: PalMetrics.appearanceTileHeight)
                    .background(isSelected ? Color(theme.palette.groupedCard) : .clear, in: shape)
                    .overlay(shape.strokeBorder(Color(theme.palette.tileStroke), lineWidth: isSelected ? 0 : PalMetrics.separatorThickness))
                Text(title)
                    .hermesText(.rowTitle)
                    .foregroundStyle(Color(isSelected ? theme.palette.textPrimary : theme.palette.textSecondary))
                    .lineLimit(1)
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(Text(title))
        .accessibilityAddTraits(isSelected ? [.isButton, .isSelected] : .isButton)
        .accessibilityIdentifier(accessibilityIdentifier)
    }
}

extension PalMetrics {
    public static let appearanceTileHeight: CGFloat = 80
    public static let appearanceTileSpacing: CGFloat = 8
    public static let appearanceRowSpacing: CGFloat = 30
}

public enum AppearanceTileIcon: View {
    case followSystem
    case light
    case dark
    case black

    public var body: some View {
        glyph(ink: .primary)
    }

    @ViewBuilder
    func glyph(ink: PalIconInk) -> some View {
        switch self {
        case .followSystem:
            PalIcon("circle.lefthalf.filled", ink: ink).font(.ramp(iOS: .title, mac: .largeTitle))
        case .light:
            PalIcon("sun.max.fill", ink: ink).font(.ramp(iOS: .title, mac: .largeTitle))
        case .dark:
            PalIcon("moon.fill", ink: ink).font(.ramp(iOS: .title2, mac: .largeTitle))
        case .black:
            Circle().frame(width: 26, height: 26)
        }
    }
}
