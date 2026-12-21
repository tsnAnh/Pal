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

    private var fill: Color {
        #if os(macOS)
        PalTokens.elevated
        #else
        Color(theme.palette.groupedCard)
        #endif
    }

    public var body: some View {
        let shape = RoundedRectangle(cornerRadius: AppearanceTileMetrics.radius, style: .continuous)
        Button(action: action) {
            VStack(spacing: AppearanceTileMetrics.labelGap) {
                icon
                    .frame(height: AppearanceTileMetrics.previewHeight)
                    .overlay(alignment: .topTrailing) { if isSelected { check } }
                Text(title)
                    .font(.ramp(iOS: .subheadline, mac: .subheadline))
                    .foregroundStyle(Color(theme.palette.textPrimary))
                    .lineLimit(1)
            }
            .padding(AppearanceTileMetrics.padding)
            .frame(maxWidth: .infinity)
            .background(fill, in: shape)
            .overlay(shape.strokeBorder(Color(theme.palette.textPrimary), lineWidth: isSelected ? 2 : 0))
            .contentShape(shape)
        }
        .buttonStyle(.plain)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(Text(title))
        .accessibilityAddTraits(isSelected ? [.isButton, .isSelected] : .isButton)
        .accessibilityIdentifier(accessibilityIdentifier)
    }

    private var check: some View {
        PalIcon("checkmark", ink: .onInverseFill)
            .font(.system(size: 11, weight: .bold))
            .frame(width: 22, height: 22)
            .background(Color(theme.palette.textPrimary), in: Circle())
            .padding(6)
            .accessibilityHidden(true)
    }
}

enum AppearanceTileMetrics {
    static let radius: CGFloat = {
        #if os(macOS)
        12
        #else
        16
        #endif
    }()
    static let previewHeight: CGFloat = {
        #if os(macOS)
        70
        #else
        104
        #endif
    }()
    static let padding: CGFloat = {
        #if os(macOS)
        8
        #else
        10
        #endif
    }()
    static let labelGap: CGFloat = 9
    static let previewRadius: CGFloat = 10
}

extension PalMetrics {
    public static let appearanceTileSpacing: CGFloat = 10
}

public enum AppearanceTileIcon: View {
    case followSystem
    case light
    case dark
    case black

    public var body: some View {
        switch self {
        case .followSystem:
            ZStack {
                AppearancePreview(look: .light)
                AppearancePreview(look: .dark).clipShape(AppearanceDiagonal())
            }
        case .light: AppearancePreview(look: .light)
        case .dark: AppearancePreview(look: .dark)
        case .black: AppearancePreview(look: .black)
        }
    }
}

struct AppearanceDiagonal: Shape {
    func path(in rect: CGRect) -> Path {
        var path = Path()
        path.move(to: CGPoint(x: rect.minX + rect.width * 0.58, y: rect.minY))
        path.addLine(to: CGPoint(x: rect.maxX, y: rect.minY))
        path.addLine(to: CGPoint(x: rect.maxX, y: rect.maxY))
        path.addLine(to: CGPoint(x: rect.minX + rect.width * 0.38, y: rect.maxY))
        path.closeSubpath()
        return path
    }
}

struct AppearancePreview: View {
    enum Look {
        case light
        case dark
        case black

        var background: Color {
            switch self {
            case .light: Color(rgb: 0xF5F5F5)
            case .dark: Color(rgb: 0x121212)
            case .black: Color(rgb: 0x000000)
            }
        }

        var bar: Color {
            switch self {
            case .light: Color(rgb: 0xDEDEDE)
            case .dark: Color(rgb: 0x2A2A2A)
            case .black: Color(rgb: 0x1C1C1C)
            }
        }

        var accent: Color { self == .light ? Color(rgb: 0x1C1C1C) : Color(rgb: 0xEDEDED) }
    }

    let look: Look

    var body: some View {
        GeometryReader { proxy in
            let size = proxy.size
            ZStack(alignment: .topLeading) {
                look.background
                bar(look.bar, CGRect(x: 0.09, y: 0.12, width: 0.42, height: 0.12), in: size)
                bar(look.accent, CGRect(x: 0.44, y: 0.33, width: 0.48, height: 0.16), in: size)
                bar(look.bar, CGRect(x: 0.09, y: 0.55, width: 0.30, height: 0.13), in: size)
                bar(look.bar, CGRect(x: 0.09, y: 0.77, width: 0.82, height: 0.14), in: size)
            }
        }
        .clipShape(RoundedRectangle(cornerRadius: AppearanceTileMetrics.previewRadius, style: .continuous))
        .accessibilityHidden(true)
    }

    private func bar(_ color: Color, _ unit: CGRect, in size: CGSize) -> some View {
        RoundedRectangle(cornerRadius: 6, style: .continuous)
            .fill(color)
            .frame(width: size.width * unit.width, height: size.height * unit.height)
            .offset(x: size.width * unit.minX, y: size.height * unit.minY)
    }
}
