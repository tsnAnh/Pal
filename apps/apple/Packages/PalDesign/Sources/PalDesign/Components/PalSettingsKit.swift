import SwiftUI

enum PalToneSwatches {
    static let red = PalSwatch(dark: (0xFF5A5F, 1), light: (0xE5484D, 1))
    static let redSoft = PalSwatch(dark: (0xFF5A5F, 0.16), light: (0xE5484D, 0.12))
    static let redText = PalSwatch(dark: (0xFF8A8D, 1), light: (0xD13438, 1))
    static let green = PalSwatch(dark: (0x30D158, 1), light: (0x1F9D47, 1))
    static let greenSoft = PalSwatch(dark: (0x30D158, 0.14), light: (0x1F9D47, 0.12))
    static let orange = PalSwatch(dark: (0xF58A06, 1), light: (0xE07A00, 1))
    static let purple = PalSwatch(dark: (0xD49BF7, 1), light: (0x8E3FB5, 1))
    static let purpleSoft = PalSwatch(dark: (0xBF5AF2, 0.16), light: (0x8E3FB5, 0.12))
    static let iconTile = PalSwatch(dark: (0x2C2C2C, 1), light: (0xF0F0F0, 1))
}

public enum PalTone: Sendable, Equatable {
    case neutral
    case good
    case bad
    case warning
    case accent

    public var solid: Color {
        switch self {
        case .neutral: PalTokens.textSecondary
        case .good: PalToneSwatches.green.color
        case .bad: PalToneSwatches.red.color
        case .warning: PalToneSwatches.orange.color
        case .accent: PalToneSwatches.purple.color
        }
    }

    public var softFill: Color {
        switch self {
        case .neutral: PalTokens.control
        case .good: PalToneSwatches.greenSoft.color
        case .bad: PalToneSwatches.redSoft.color
        case .warning: PalToneSwatches.orange.color.opacity(0.16)
        case .accent: PalToneSwatches.purpleSoft.color
        }
    }

    public var softText: Color {
        switch self {
        case .neutral: PalTokens.textSecondary
        case .good: PalToneSwatches.green.color
        case .bad: PalToneSwatches.redText.color
        case .warning: PalToneSwatches.orange.color
        case .accent: PalToneSwatches.purple.color
        }
    }
}

public struct PalTag: View {
    private let text: String
    private let tone: PalTone

    public init(_ text: String, tone: PalTone = .neutral) {
        self.text = text
        self.tone = tone
    }

    public var body: some View {
        Text(text)
            .font(.caption.weight(.medium))
            .foregroundStyle(tone.softText)
            .lineLimit(1)
            .padding(.horizontal, 9)
            .padding(.vertical, 3)
            .background(tone.softFill, in: Capsule())
    }
}

public struct PalIconTile: View {
    private let symbol: String
    private let size: CGFloat
    private let tone: PalTone

    public init(_ symbol: String, size: CGFloat = 30, tone: PalTone = .neutral) {
        self.symbol = symbol
        self.size = size
        self.tone = tone
    }

    public var body: some View {
        PalIcon(symbol, ink: tone == .neutral ? .secondary : .custom(tone.softText))
            .font(size >= 48 ? .title : .subheadline)
            .frame(width: size, height: size)
            .background(
                tone == .neutral ? PalToneSwatches.iconTile.color : tone.softFill,
                in: RoundedRectangle(cornerRadius: size * 0.27, style: .continuous)
            )
            .accessibilityHidden(true)
    }
}

public struct PalMeterBar: View {
    private let fraction: Double
    private let tone: PalTone
    private let height: CGFloat

    public init(fraction: Double, tone: PalTone = .warning, height: CGFloat = 8) {
        self.fraction = fraction
        self.tone = tone
        self.height = height
    }

    public var body: some View {
        GeometryReader { proxy in
            Capsule()
                .fill(PalTokens.control)
                .overlay(alignment: .leading) {
                    Capsule()
                        .fill(tone.solid)
                        .frame(width: max(fraction > 0 ? height : 0, proxy.size.width * min(1, max(0, fraction))))
                }
        }
        .frame(height: height)
        .accessibilityHidden(true)
    }
}
