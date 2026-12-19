import PalDesign
import SwiftUI

struct HomeEmptyBlock: View {
    let hero: [BotRow]
    let createBot: () -> Void

    private var title: String {
        switch hero.count {
        case 0: String(localized: "No bots yet")
        case 1: String(localized: "\(hero[0].displayName) is here, and that's it")
        default: String(localized: "Your pinned bots are here, and that's it")
        }
    }

    var body: some View {
        VStack(spacing: 8) {
            Text(title)
                .font(.ramp(iOS: .title3, mac: .title3, weight: .semibold))
                .foregroundStyle(PalTokens.textPrimary)
                .accessibilityAddTraits(.isHeader)
            Text("Add a bot for a job you do often, like research, design, or a daily brief.")
                .font(.ramp(iOS: .subheadline, mac: .body))
                .foregroundStyle(PalTokens.textSecondary)
            Button(action: createBot) {
                Text("Create a bot")
                    .hermesText(.largePill)
                    .foregroundStyle(PalTokens.inverseText)
                    .padding(.horizontal, PalMetrics.homeEmptyPillHorizontalPadding)
                    .frame(minHeight: PalMetrics.homeEmptyPillHeight)
                    .background(PalTokens.inverseFill, in: Capsule())
                    .contentShape(Capsule())
            }
            .buttonStyle(.plain)
            .padding(.top, 8)
            .accessibilityIdentifier("homeEmptyCreateBot")
        }
        .multilineTextAlignment(.center)
        .fixedSize(horizontal: false, vertical: true)
        .frame(maxWidth: .infinity)
        .padding(.horizontal, PalMetrics.homeEmptyHorizontalPadding)
        .padding(.vertical, PalMetrics.homeEmptyTopGap)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("homeEmpty")
    }
}

struct HomeOfflineCard: View {
    let hasContent: Bool

    private var shape: RoundedRectangle { RoundedRectangle(cornerRadius: PalMetrics.cardRadius, style: .continuous) }

    private var detail: String {
        hasContent
            ? String(localized: "Pal can't reach your server and keeps trying. Your bots' newest messages show up when it's back.")
            : String(localized: "Pal can't reach your server and keeps trying. Your bots show up when it's back.")
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: 8) {
                PalIcon("wifi.slash", ink: .destructive)
                    .font(.ramp(iOS: .body, mac: .body))
                    .accessibilityHidden(true)
                Text("You're offline")
                    .font(.ramp(iOS: .headline, mac: .headline))
                    .foregroundStyle(PalTokens.textPrimary)
                Spacer(minLength: 0)
                ProgressView().controlSize(.small)
            }
            Text(detail)
                .font(.ramp(iOS: .subheadline, mac: .body))
                .foregroundStyle(PalTokens.textSecondary)
                .fixedSize(horizontal: false, vertical: true)
        }
        .padding(PalMetrics.screenMargin)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(PalTokens.elevated, in: shape)
        .overlay(shape.strokeBorder(PalTokens.borderStrong, lineWidth: 1))
        .padding(.horizontal, PalMetrics.screenMargin)
        .padding(.bottom, PalMetrics.homeRowVerticalPadding)
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("homeOffline")
    }
}

struct HomeLoadingSkeleton: View {
    private static let previewFractions: [CGFloat] = [0.92, 0.78, 0.86, 0.64]

    var body: some View {
        VStack(spacing: 0) {
            HStack(spacing: PalMetrics.heroSpacing) {
                ForEach(0..<3, id: \.self) { _ in
                    VStack(spacing: PalMetrics.heroNameGap) {
                        Circle().fill(PalTokens.hover).frame(width: PalMetrics.heroDiameter, height: PalMetrics.heroDiameter)
                        bar(width: 56, height: 12)
                    }
                    .frame(width: PalMetrics.heroCellWidth)
                }
            }
            .padding(.top, PalMetrics.heroTopPadding)
            .padding(.bottom, PalMetrics.heroRowSpacing)
            ForEach(Self.previewFractions.indices, id: \.self) { index in
                HStack(alignment: .top, spacing: PalMetrics.homeRowGap) {
                    Circle().fill(PalTokens.hover).frame(width: PalMetrics.homeRowAvatarSlot, height: PalMetrics.homeRowAvatarSlot)
                    VStack(alignment: .leading, spacing: 8) {
                        bar(width: 120, height: 14)
                        RoundedRectangle(cornerRadius: 6, style: .continuous)
                            .fill(PalTokens.hover)
                            .frame(height: 12)
                            .containerRelativeFrame(.horizontal, alignment: .leading) { width, _ in
                                (width - PalMetrics.homeRowDividerInset - PalMetrics.homeRowInset) * Self.previewFractions[index]
                            }
                    }
                    .padding(.top, 4)
                    Spacer(minLength: 0)
                }
                .padding(.horizontal, PalMetrics.homeRowInset)
                .padding(.vertical, PalMetrics.homeRowVerticalPadding)
            }
            HStack(spacing: 8) {
                ProgressView().controlSize(.small)
                Text("Loading bots")
                    .font(.ramp(iOS: .footnote, mac: .caption))
                    .foregroundStyle(PalTokens.textTertiary)
            }
            .padding(.top, PalMetrics.screenMargin)
        }
        .frame(maxWidth: .infinity)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(Text("Loading bots"))
        .accessibilityIdentifier("homeLoading")
    }

    private func bar(width: CGFloat, height: CGFloat) -> some View {
        RoundedRectangle(cornerRadius: 6, style: .continuous)
            .fill(PalTokens.hover)
            .frame(width: width, height: height)
    }
}
