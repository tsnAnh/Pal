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

struct HomeStateLayout {
    let heroDiameter: CGFloat
    let heroCellWidth: CGFloat
    let heroSpacing: CGFloat
    let heroNameGap: CGFloat
    let heroNameBar: CGSize
    let heroTopPadding: CGFloat
    let heroBottomPadding: CGFloat
    let rowAvatar: CGFloat
    let rowGap: CGFloat
    let rowInset: CGFloat
    let rowVerticalPadding: CGFloat
    let rowTitleBar: CGSize?
    let rowLineHeight: CGFloat
    let rowLineFractions: [CGFloat]
    let captionTopPadding: CGFloat
    let cardMargin: CGFloat

    var textLeading: CGFloat { rowInset + rowAvatar + rowGap }

    static let phone = HomeStateLayout(
        heroDiameter: PalMetrics.heroDiameter,
        heroCellWidth: PalMetrics.heroCellWidth,
        heroSpacing: PalMetrics.heroSpacing,
        heroNameGap: PalMetrics.heroNameGap,
        heroNameBar: CGSize(width: 56, height: 12),
        heroTopPadding: PalMetrics.heroTopPadding,
        heroBottomPadding: PalMetrics.heroRowSpacing,
        rowAvatar: PalMetrics.homeRowAvatarSlot,
        rowGap: PalMetrics.homeRowGap,
        rowInset: PalMetrics.homeRowInset,
        rowVerticalPadding: PalMetrics.homeRowVerticalPadding,
        rowTitleBar: CGSize(width: 120, height: 14),
        rowLineHeight: 12,
        rowLineFractions: [0.92, 0.78, 0.86, 0.64],
        captionTopPadding: PalMetrics.screenMargin,
        cardMargin: PalMetrics.screenMargin
    )
}

struct HomeOfflineCard: View {
    let hasContent: Bool
    var layout = HomeStateLayout.phone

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
        .padding(.horizontal, layout.cardMargin)
        .padding(.bottom, PalMetrics.homeRowVerticalPadding)
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("homeOffline")
    }
}

struct HomeLoadingSkeleton: View {
    var layout = HomeStateLayout.phone

    var body: some View {
        VStack(spacing: 0) {
            HomeSkeletonHero(layout: layout)
                .padding(.top, layout.heroTopPadding)
                .padding(.bottom, layout.heroBottomPadding)
            HomeSkeletonRows(layout: layout)
        }
        .frame(maxWidth: .infinity)
    }
}

struct HomeSkeletonHero: View {
    let layout: HomeStateLayout

    var body: some View {
        HStack(spacing: layout.heroSpacing) {
            ForEach(0..<3, id: \.self) { _ in
                VStack(spacing: layout.heroNameGap) {
                    Circle().fill(PalTokens.hover).frame(width: layout.heroDiameter, height: layout.heroDiameter)
                    HomeSkeletonBar(size: layout.heroNameBar)
                }
                .frame(width: layout.heroCellWidth)
            }
        }
        .accessibilityHidden(true)
    }
}

struct HomeSkeletonRows: View {
    let layout: HomeStateLayout

    var body: some View {
        VStack(spacing: 0) {
            ForEach(layout.rowLineFractions.indices, id: \.self) { index in
                HStack(alignment: layout.rowTitleBar == nil ? .center : .top, spacing: layout.rowGap) {
                    Circle().fill(PalTokens.hover).frame(width: layout.rowAvatar, height: layout.rowAvatar)
                    VStack(alignment: .leading, spacing: 8) {
                        if let title = layout.rowTitleBar { HomeSkeletonBar(size: title) }
                        RoundedRectangle(cornerRadius: 6, style: .continuous)
                            .fill(PalTokens.hover)
                            .frame(height: layout.rowLineHeight)
                            .containerRelativeFrame(.horizontal, alignment: .leading) { width, _ in
                                (width - layout.textLeading - layout.rowInset) * layout.rowLineFractions[index]
                            }
                    }
                    .padding(.top, layout.rowTitleBar == nil ? 0 : 4)
                    Spacer(minLength: 0)
                }
                .padding(.horizontal, layout.rowInset)
                .padding(.vertical, layout.rowVerticalPadding)
            }
            HStack(spacing: 8) {
                ProgressView().controlSize(.small)
                Text("Loading bots")
                    .font(.ramp(iOS: .footnote, mac: .caption))
                    .foregroundStyle(PalTokens.textTertiary)
            }
            .padding(.top, layout.captionTopPadding)
        }
        .frame(maxWidth: .infinity)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(Text("Loading bots"))
        .accessibilityIdentifier("homeLoading")
    }
}

private struct HomeSkeletonBar: View {
    let size: CGSize

    var body: some View {
        RoundedRectangle(cornerRadius: 6, style: .continuous)
            .fill(PalTokens.hover)
            .frame(width: size.width, height: size.height)
    }
}
