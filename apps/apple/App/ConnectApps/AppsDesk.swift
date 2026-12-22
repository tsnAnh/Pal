import PalConnect
import PalDesign
import SwiftUI

struct AppsDeskSlab<Content: View>: View {
    @ViewBuilder let content: Content

    @Environment(\.colorScheme) private var scheme

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: AppsMetrics.slabRadius, style: .continuous)
        content
            .padding(.horizontal, AppsMetrics.slabPadding)
            .padding(.vertical, AppsMetrics.slabPadding + 2)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background { fill(shape) }
            .padding(.horizontal, AppsMetrics.margin)
    }

    @ViewBuilder
    private func fill(_ shape: RoundedRectangle) -> some View {
        if scheme == .dark {
            shape.fill(LinearGradient(
                colors: [PalTokens.textPrimary.opacity(0.075), PalTokens.textPrimary.opacity(0.025)], startPoint: .top, endPoint: .bottom
            ))
        } else {
            shape.fill(PalTokens.elevated).overlay(shape.strokeBorder(PalTokens.divider, lineWidth: 0.5))
        }
    }
}

struct AppsDeskHeader: View {
    let botName: String
    let spec: BotAvatarSpec?
    let needsSignIn: Int
    let countText: String
    let showAll: (() -> Void)?

    @Environment(\.hermesTheme) private var theme
    @Environment(\.dynamicTypeSize) private var typeSize

    var body: some View {
        Group {
            if typeSize.isAccessibilitySize {
                VStack(alignment: .leading, spacing: 8) {
                    titleRow
                    HStack(spacing: 9) {
                        if needsSignIn > 0 { signInTag }
                        Spacer(minLength: 0)
                        countControl
                    }
                }
            } else {
                HStack(spacing: 9) {
                    titleRow
                    if needsSignIn > 0 { signInTag }
                    countControl
                }
            }
        }
        .padding(.horizontal, 6)
        .padding(.bottom, AppsMetrics.blockGap)
    }

    private var titleRow: some View {
        HStack(spacing: 9) {
            if let spec { BotAvatarView(spec: spec, size: AppsMetrics.deskAvatar, animated: false) }
            Text("On \(botName)’s desk")
                .font(AppsMetrics.sectionTitleFont)
                .foregroundStyle(PalTokens.textPrimary)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
                .accessibilityAddTraits(.isHeader)
                .accessibilityIdentifier("appsDeskTitle")
        }
    }

    @ViewBuilder
    private var countControl: some View {
        if let showAll {
            Button(action: showAll) { count(chevron: true) }
                .buttonStyle(.plain)
                .accessibilityLabel(Text(countText))
                .accessibilityIdentifier("connectAppsInstalledButton")
        } else {
            count(chevron: false)
        }
    }

    private func count(chevron: Bool) -> some View {
        HStack(spacing: 3) {
            Text(countText)
            if chevron { PalIcon("chevron.right", ink: .tertiary).font(.caption.weight(.semibold)) }
        }
        .font(AppsMetrics.sideFont)
        .foregroundStyle(PalTokens.textTertiary)
        .lineLimit(1)
        .fixedSize()
        .contentShape(Rectangle())
    }

    private var signInTag: some View {
        let ink = Color(theme.palette.destructive)
        return Text(needsSignIn == 1 ? String(localized: "1 needs sign-in") : String(localized: "\(needsSignIn) need sign-in"))
            .font(.caption.weight(.medium))
            .foregroundStyle(ink)
            .lineLimit(1)
            .fixedSize()
            .padding(.horizontal, 9)
            .padding(.vertical, 3)
            .background(ink.opacity(0.14), in: Capsule())
            .accessibilityIdentifier("appsDeskNeedsSignIn")
    }
}

struct AppsDeskTile: View {
    let entry: ConnectDeskEntry
    let open: () -> Void

    @Environment(\.hermesTheme) private var theme
    @Environment(\.colorScheme) private var scheme

    private var needsSignIn: Bool { entry.row.needsSignIn }

    var body: some View {
        Button(action: open) {
            VStack(spacing: 6) {
                logo
                Text(needsSignIn ? String(localized: "Sign in") : entry.row.name)
                    .font(AppsMetrics.tileLabelFont.weight(needsSignIn ? .medium : .regular))
                    .foregroundStyle(needsSignIn ? Color(theme.palette.destructive) : PalTokens.textSecondary)
                    .multilineTextAlignment(.center)
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity)
            }
            .frame(maxWidth: .infinity, alignment: .top)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(Text(needsSignIn ? "\(entry.row.name), needs sign-in" : "\(entry.row.name)"))
        .accessibilityIdentifier("connectApp-\(entry.app.id)")
    }

    private var logo: some View {
        ConnectorLogoTile(app: entry.app, size: AppsMetrics.tile, radius: AppsMetrics.tile * 0.22)
            .grayscale(needsSignIn ? 0.7 : 0)
            .brightness(needsSignIn ? (scheme == .dark ? -0.2 : -0.03) : 0)
            .opacity(needsSignIn && scheme == .light ? 0.8 : 1)
            .overlay(alignment: .topTrailing) { if needsSignIn { badge } }
    }

    private var badge: some View {
        Text(verbatim: "!")
            .font(.system(size: 12, weight: .bold))
            .foregroundStyle(Color.white)
            .frame(width: AppsMetrics.badge, height: AppsMetrics.badge)
            .background(Color(theme.palette.destructive), in: Circle())
            .overlay(Circle().strokeBorder(PalTokens.content, lineWidth: 3).padding(-1.5))
            .offset(x: 7, y: -6)
            .accessibilityHidden(true)
    }
}

struct AppsAddTile: View {
    var size = AppsMetrics.tile
    var showsLabel = true
    let add: () -> Void

    var body: some View {
        Button(action: add) {
            VStack(spacing: 6) {
                RoundedRectangle(cornerRadius: size * 0.22, style: .continuous)
                    .strokeBorder(PalTokens.textTertiary.opacity(0.6), style: StrokeStyle(lineWidth: 1.5, dash: [4, 3]))
                    .frame(width: size, height: size)
                    .overlay { PalIcon("plus", ink: .tertiary).font(.system(size: size * 0.36, weight: .regular)) }
                if showsLabel {
                    Text("Add")
                        .font(AppsMetrics.tileLabelFont)
                        .foregroundStyle(PalTokens.textSecondary)
                }
            }
            .frame(maxWidth: .infinity, alignment: .top)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(Text("Add an app"))
        .accessibilityIdentifier("appsAddTile")
    }
}

struct AppsDesk: View {
    let botName: String
    let spec: BotAvatarSpec?
    let entries: [ConnectDeskEntry]
    let needsSignIn: Int
    let open: (ConnectDeskEntry) -> Void
    let add: () -> Void
    let showAll: () -> Void

    @ScaledMetric(relativeTo: .caption) private var tileCell = AppsMetrics.tileCell

    private var columns: [GridItem] {
        [GridItem(.adaptive(minimum: tileCell), spacing: 2, alignment: .top)]
    }

    private var countText: String {
        entries.count == 1 ? String(localized: "1 app") : String(localized: "\(entries.count) apps")
    }

    var body: some View {
        AppsDeskSlab {
            VStack(spacing: 0) {
                AppsDeskHeader(botName: botName, spec: spec, needsSignIn: needsSignIn, countText: countText, showAll: showAll)
                LazyVGrid(columns: columns, spacing: AppsMetrics.tileGap) {
                    ForEach(entries) { entry in AppsDeskTile(entry: entry) { open(entry) } }
                    AppsAddTile(add: add)
                }
            }
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("appsDesk")
    }
}

struct AppsEmptyDesk: View {
    let botName: String
    let spec: BotAvatarSpec?
    let add: () -> Void

    var body: some View {
        AppsDeskSlab {
            VStack(spacing: 0) {
                AppsDeskHeader(botName: botName, spec: spec, needsSignIn: 0, countText: String(localized: "No apps yet"), showAll: nil)
                HStack(spacing: 16) {
                    AppsAddTile(size: AppsMetrics.emptyTile, showsLabel: false, add: add)
                        .frame(width: AppsMetrics.emptyTile)
                    VStack(alignment: .leading, spacing: 3) {
                        Text("\(botName) has no apps yet")
                            .font(AppsMetrics.sectionTitleFont)
                            .foregroundStyle(PalTokens.textPrimary)
                        Text("Apps let \(botName) work in your tools. Add the first one.")
                            .font(AppsMetrics.sideFont)
                            .foregroundStyle(PalTokens.textSecondary)
                            .fixedSize(horizontal: false, vertical: true)
                        Button(action: add) { Text("Add an app") }
                            .glassButtonStyle(prominent: true, tint: PalTokens.inverseFill)
                            .buttonBorderShape(.capsule)
                            .padding(.top, 7)
                            .accessibilityIdentifier("appsAddFirst")
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
                .padding(.horizontal, 6)
            }
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("appsDeskEmpty")
    }
}

struct AppsDeskSkeleton: View {
    private var columns: [GridItem] {
        [GridItem(.adaptive(minimum: AppsMetrics.tileCell), spacing: 2, alignment: .top)]
    }

    var body: some View {
        AppsDeskSlab {
            VStack(spacing: 0) {
                HStack(spacing: 9) {
                    AppsSkeletonShape(width: AppsMetrics.deskAvatar, height: AppsMetrics.deskAvatar, radius: AppsMetrics.deskAvatar / 2)
                    AppsSkeletonShape(width: 120)
                    Spacer(minLength: 0)
                    AppsSkeletonShape(width: 46)
                }
                .padding(.horizontal, 6)
                .padding(.bottom, AppsMetrics.blockGap)
                LazyVGrid(columns: columns, spacing: AppsMetrics.tileGap) {
                    ForEach(0..<8, id: \.self) { _ in
                        VStack(spacing: 6) {
                            AppsSkeletonShape(width: AppsMetrics.tile, height: AppsMetrics.tile, radius: AppsMetrics.tile * 0.22)
                            AppsSkeletonShape(width: AppsMetrics.tile - 12, height: 9)
                        }
                    }
                }
            }
        }
        .accessibilityHidden(true)
        .accessibilityIdentifier("appsDeskLoading")
    }
}
