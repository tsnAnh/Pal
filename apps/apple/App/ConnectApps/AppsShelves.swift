import PalConnect
import PalDesign
import SwiftUI

struct AppsCard: View {
    let entry: ConnectDeskEntry
    let perform: () -> Void

    @Environment(\.colorScheme) private var scheme
    @Environment(\.hermesTheme) private var theme

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: AppsMetrics.cardRadius, style: .continuous)
        VStack(alignment: .leading, spacing: 0) {
            HStack(alignment: .top, spacing: 8) {
                ConnectorLogoTile(app: entry.app, size: AppsMetrics.cardLogo, radius: AppsMetrics.cardLogo * 0.22)
                Spacer(minLength: 0)
                ConnectCapsule(
                    state: entry.row.state, identifier: "connectApp-\(entry.app.id)-action", title: entry.app.capsuleTitle,
                    isProminent: entry.app.isOnePassword, perform: perform
                )
            }
            Text(entry.row.name)
                .font(AppsMetrics.cardNameFont)
                .foregroundStyle(PalTokens.textPrimary)
                .lineLimit(1)
                .padding(.top, 10)
            Text(entry.row.cardLine)
                .font(AppsMetrics.cardTextFont)
                .foregroundStyle(entry.row.hasProblem ? Color(theme.palette.destructive) : PalTokens.textSecondary)
                .lineLimit(3)
                .multilineTextAlignment(.leading)
                .padding(.top, 2)
            Spacer(minLength: 0)
        }
        .padding(AppsMetrics.cardPadding)
        .frame(width: AppsMetrics.cardWidth, alignment: .topLeading)
        .frame(minHeight: AppsMetrics.cardHeight, alignment: .topLeading)
        .background { background(shape) }
        .clipShape(shape)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("connectApp-\(entry.app.id)")
    }

    private func background(_ shape: RoundedRectangle) -> some View {
        let tint = ConnectorBrandTint.color(for: entry.app)
        return ZStack {
            shape.fill(PalTokens.elevated)
            if let tint {
                shape.fill(RadialGradient(
                    colors: [tint.opacity(scheme == .dark ? 0.26 : 0.15), .clear], center: .topLeading, startRadius: 0,
                    endRadius: AppsMetrics.cardWidth * 0.95
                ))
            }
            if scheme == .light { shape.strokeBorder(PalTokens.divider, lineWidth: 0.5) }
        }
    }
}

struct AppsShelf: View {
    let group: ConnectSectionEntries
    let perform: (ConnectDeskEntry) -> Void
    let seeAll: () -> Void

    var body: some View {
        VStack(spacing: 0) {
            AppsBlockTitle(title: group.section.title, identifier: groupIdentifier) {
                AppsTextAction(
                    title: String(localized: "See all \(group.section.total)"), identifier: "appsShelfSeeAll-\(group.section.id)", action: seeAll
                )
            }
            ScrollView(.horizontal) {
                LazyHStack(alignment: .top, spacing: 10) {
                    ForEach(group.entries.prefix(ConnectAppsLayout.shelfCardLimit)) { entry in
                        AppsCard(entry: entry) { perform(entry) }
                    }
                }
            }
            .contentMargins(.horizontal, AppsMetrics.margin, for: .scrollContent)
            .scrollIndicators(.hidden)
            .palHorizontalEdgeFade()
        }
    }

    private var groupIdentifier: String {
        if case .category(let name) = group.section.kind { "connectAppsSection-\(name)" } else { "connectAppsSection-\(group.section.id)" }
    }
}

struct AppsShelfSkeleton: View {
    var body: some View {
        VStack(spacing: 0) {
            HStack { AppsSkeletonShape(width: 130); Spacer(minLength: 0) }
                .padding(.horizontal, AppsMetrics.margin + 4)
                .padding(.top, AppsMetrics.sectionTop)
                .padding(.bottom, AppsMetrics.sectionBottom + 2)
            HStack(spacing: 10) {
                ForEach(0..<3, id: \.self) { _ in
                    VStack(alignment: .leading, spacing: 0) {
                        HStack {
                            AppsSkeletonShape(width: AppsMetrics.cardLogo, height: AppsMetrics.cardLogo, radius: 9)
                            Spacer(minLength: 0)
                            AppsSkeletonShape(width: 70, height: 28, radius: 14)
                        }
                        AppsSkeletonShape(width: 90).padding(.top, 14)
                        AppsSkeletonShape(width: 150).padding(.top, 10)
                        AppsSkeletonShape(width: 110).padding(.top, 7)
                        Spacer(minLength: 0)
                    }
                    .padding(AppsMetrics.cardPadding)
                    .frame(width: AppsMetrics.cardWidth, height: AppsMetrics.cardHeight, alignment: .topLeading)
                    .background(PalTokens.elevated, in: RoundedRectangle(cornerRadius: AppsMetrics.cardRadius, style: .continuous))
                }
            }
            .padding(.horizontal, AppsMetrics.margin)
            .frame(maxWidth: .infinity, alignment: .leading)
            .clipped()
        }
        .accessibilityHidden(true)
    }
}
