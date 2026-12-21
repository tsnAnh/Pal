import PalDesign
import SwiftUI

enum SettingsTone {
    case good
    case warning
    case critical
    case quiet

    var color: Color {
        switch self {
        case .good: .green
        case .warning: .orange
        case .critical: .red
        case .quiet: PalTokens.textTertiary
        }
    }
}

enum SettingsHeroMetrics {
    static var isMac: Bool { SettingsPlatform.current == .mac }
    static let tileSide: CGFloat = 56
    static let tileRadius: CGFloat = 16
    static let versionSize: CGFloat = 46
    static let headlineSize: CGFloat = 18
    static let detailWidth: CGFloat = 340
    static var pulseSide: CGFloat { isMac ? 52 : 64 }
    static var rowTileSide: CGFloat { isMac ? 24 : 30 }
}

private struct SettingsPageMargin: ViewModifier {
    @Environment(\.groupedCardStyle) private var style

    func body(content: Content) -> some View {
        content.padding(.horizontal, SettingsHeroMetrics.isMac ? 0 : style.margin)
    }
}

extension View {
    func settingsPageMargin() -> some View { modifier(SettingsPageMargin()) }
}

struct SettingsIconTile: View {
    enum Size {
        case row
        case hero
    }

    let symbol: String
    var size = Size.row
    var fill: Color?
    var glyph: Color?

    @Environment(\.hermesTheme) private var theme

    private var side: CGFloat { size == .hero ? SettingsHeroMetrics.tileSide : SettingsHeroMetrics.rowTileSide }
    private var radius: CGFloat { size == .hero ? SettingsHeroMetrics.tileRadius : side * 0.27 }
    private var glyphSize: CGFloat { size == .hero ? 28 : (SettingsHeroMetrics.isMac ? 13 : 17) }

    private var defaultFill: Color {
        SettingsHeroMetrics.isMac ? PalTokens.control : Color(theme.palette.separator).opacity(0.5)
    }

    var body: some View {
        PalIcon(symbol, ink: glyph.map(PalIconInk.custom) ?? .secondary)
            .font(.system(size: glyphSize, weight: .regular))
            .frame(width: side, height: side)
            .background(fill ?? defaultFill, in: RoundedRectangle(cornerRadius: radius, style: .continuous))
            .accessibilityHidden(true)
    }
}

struct SettingsPulse: View {
    let tone: SettingsTone

    private var side: CGFloat { SettingsHeroMetrics.pulseSide }

    var body: some View {
        ZStack {
            Circle().fill(tone.color.opacity(0.07)).frame(width: side + 20, height: side + 20)
            Circle().fill(tone.color.opacity(0.14)).frame(width: side, height: side)
            Circle()
                .fill(tone.color)
                .frame(width: 22, height: 22)
                .shadow(color: tone.color.opacity(0.7), radius: 8)
        }
        .frame(width: side + 20, height: side + 20)
        .accessibilityHidden(true)
    }
}

struct SettingsSkeleton: View {
    var width: CGFloat = 120
    var height: CGFloat = 14

    var body: some View {
        RoundedRectangle(cornerRadius: 6, style: .continuous)
            .fill(PalTokens.control)
            .frame(width: width, height: height)
            .accessibilityHidden(true)
    }
}

struct SettingsTag: View {
    let text: String
    var tone = SettingsTone.quiet

    private var foreground: Color { tone == .quiet ? PalTokens.textSecondary : tone.color }
    private var background: Color { tone == .quiet ? PalTokens.control : tone.color.opacity(0.14) }

    var body: some View {
        Text(text)
            .font(.system(size: 12, weight: .medium))
            .foregroundStyle(foreground)
            .padding(.horizontal, 9)
            .padding(.vertical, 3)
            .background(background, in: Capsule())
            .fixedSize()
    }
}

struct SettingsHeroLayout<Content: View>: View {
    @ViewBuilder let content: Content

    var body: some View {
        VStack(spacing: 4) { content }
            .frame(maxWidth: .infinity)
            .settingsPageMargin()
            .padding(.top, 14)
            .accessibilityElement(children: .contain)
    }
}

struct SettingsHeroLabel: View {
    let text: String

    var body: some View {
        Text(text)
            .font(.ramp(iOS: .footnote, mac: .subheadline))
            .foregroundStyle(PalTokens.textTertiary)
    }
}

struct SettingsHeroValue: View {
    let text: String
    var monospaced = false
    var compact = false
    var identifier: String?

    @ScaledMetric(relativeTo: .largeTitle) private var size = SettingsHeroMetrics.versionSize

    private var font: Font {
        compact
            ? .system(.title2, design: monospaced ? .monospaced : .default, weight: .bold)
            : .system(size: size, weight: .bold, design: monospaced ? .monospaced : .default)
    }

    var body: some View {
        Text(text.isEmpty ? " " : text)
            .font(font)
            .tracking(compact ? 0 : -1)
            .foregroundStyle(PalTokens.textPrimary)
            .multilineTextAlignment(.center)
            .minimumScaleFactor(0.5)
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity)
            .accessibilityIdentifier(identifier ?? "settingsHeroValue")
    }
}

struct SettingsHeroHeadline: View {
    let text: String
    var identifier: String?

    @ScaledMetric(relativeTo: .title3) private var size = SettingsHeroMetrics.headlineSize

    var body: some View {
        Text(text.isEmpty ? " " : text)
            .font(.system(size: size, weight: .bold))
            .foregroundStyle(PalTokens.textPrimary)
            .multilineTextAlignment(.center)
            .fixedSize(horizontal: false, vertical: true)
            .padding(.top, 8)
            .accessibilityIdentifier(identifier ?? "settingsHeroHeadline")
    }
}

struct SettingsHeroDetail: View {
    let text: String
    var identifier: String?

    var body: some View {
        Text(text)
            .font(.ramp(iOS: .footnote, mac: .subheadline))
            .foregroundStyle(PalTokens.textSecondary)
            .multilineTextAlignment(.center)
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: SettingsHeroMetrics.detailWidth)
            .accessibilityIdentifier(identifier ?? "settingsHeroDetail")
    }
}

struct SettingsHeroButtons<Content: View>: View {
    @ViewBuilder let content: Content

    var body: some View {
        HStack(spacing: 8) { content }
            .buttonBorderShape(.capsule)
            .padding(.top, 12)
    }
}

struct SettingsStatusHero: View {
    let tone: SettingsTone
    let label: String
    let headline: String
    var lines: [String] = []
    var isLoading = false
    var identifier = "settingsStatusHero"

    @ScaledMetric(relativeTo: .title) private var headlineSize = 26

    var body: some View {
        HStack(spacing: 6) {
            SettingsPulse(tone: tone)
            VStack(alignment: .leading, spacing: 2) {
                SettingsHeroLabel(text: label)
                if isLoading {
                    SettingsSkeleton(width: 140, height: 26).padding(.vertical, 2)
                } else {
                    Text(headline)
                        .font(.system(size: headlineSize, weight: .bold))
                        .foregroundStyle(PalTokens.textPrimary)
                        .fixedSize(horizontal: false, vertical: true)
                        .accessibilityIdentifier("\(identifier)-headline")
                }
                ForEach(lines, id: \.self) { line in
                    Text(line)
                        .font(.ramp(iOS: .footnote, mac: .subheadline))
                        .foregroundStyle(PalTokens.textSecondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            Spacer(minLength: 0)
        }
        .settingsPageMargin()
        .padding(.top, 8)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier(identifier)
    }
}
