import PalDesign
import PalSettings
import SwiftUI

struct UsageHero: View {
    let headline: UsageHeadline
    let now: Date

    private var tone: PalTone { headline.meter.isExhausted ? .bad : .warning }

    private var detail: String {
        let parts = [headline.meter.displayTitle(), headline.meter.resetText(now: now)].compactMap { $0 }
        return parts.joined(separator: ". ") + "."
    }

    var body: some View {
        HStack(spacing: 16) {
            UsageRing(fraction: headline.meter.fraction, tone: tone, label: headline.meter.percentText)
            VStack(alignment: .leading, spacing: 4) {
                Text(headline.account.title)
                    .font(.ramp(iOS: .headline, mac: .headline, weight: .semibold))
                    .foregroundStyle(PalTokens.textPrimary)
                    .lineLimit(2)
                Text(detail)
                    .hermesText(.rowSubtitle)
                    .foregroundStyle(PalTokens.textSecondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Spacer(minLength: 0)
        }
        .padding(.horizontal, SettingsSurface.rowInset)
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("usageHero")
    }
}

struct UsageRing: View {
    let fraction: Double
    let tone: PalTone
    let label: String

    @ScaledMetric(relativeTo: .title) private var diameter: CGFloat = 84
    private let lineWidth: CGFloat = 9

    var body: some View {
        ZStack {
            Circle().stroke(PalTokens.control, lineWidth: lineWidth)
            Circle()
                .trim(from: 0, to: min(1, max(0, fraction)))
                .stroke(tone.solid, style: StrokeStyle(lineWidth: lineWidth, lineCap: .round))
                .rotationEffect(.degrees(-90))
            Text(label)
                .font(.ramp(iOS: .title3, mac: .title3, weight: .semibold))
                .foregroundStyle(PalTokens.textPrimary)
        }
        .frame(width: diameter, height: diameter)
        .accessibilityHidden(true)
    }
}
