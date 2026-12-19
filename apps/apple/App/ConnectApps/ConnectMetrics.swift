import PalDesign
import SwiftUI

enum ConnectMetrics {
    #if os(macOS)
    static let tileSize: CGFloat = 32
    static let tileRadius: CGFloat = 8
    static let heroTileSize: CGFloat = 56
    static let groupRadius: CGFloat = PalMetrics.cardRadius
    static let groupMargin: CGFloat = PalMetrics.screenMargin
    static let rowMinHeight: CGFloat = 52
    static let rowInset: CGFloat = 4
    static let paneMargin: CGFloat = 20
    static let compactChips = true
    static let noResultsTop: CGFloat = 72
    static let cardRowInset: CGFloat = 14
    static let chipsTop: CGFloat = 0
    static let rowVerticalPadding: CGFloat = 8
    static let tileToTextGap: CGFloat = 12
    static let subtitleLineLimit = 1
    static let sectionTitleInset: CGFloat = 2
    static let sectionTitleTop: CGFloat = 16
    static let sectionTitleBottom: CGFloat = 4
    static let sectionTitleInk = PalTokens.textPrimary
    static let connectedTitle = String(localized: "Connected")
    static let rowTitleFont: Font = .body.weight(.semibold)
    static let sectionTitleFont: Font = .body.weight(.semibold)
    static let statusInset: CGFloat = 14
    static let detailTitleInset: CGFloat = 2
    static let detailSectionTop: CGFloat = 18
    static let infoRowMinHeight: CGFloat = 40
    static let heroTileRadius: CGFloat = 12
    static let waitsInHeader = false
    static let detailTextAlignment = TextAlignment.leading
    static let detailFrameAlignment = Alignment.leading
    static let statusTop: CGFloat = 16
    static let inkButtonWidth: CGFloat? = nil
    static let inkButtonHeight: CGFloat = 28
    #else
    static let tileSize: CGFloat = 40
    static let tileRadius: CGFloat = 12
    static let heroTileSize: CGFloat = 64
    static let groupRadius: CGFloat = 26
    static let groupMargin: CGFloat = 20
    static let rowMinHeight: CGFloat = 62
    static let rowInset: CGFloat = 16
    static let paneMargin: CGFloat = 20
    static let compactChips = false
    static let noResultsTop: CGFloat = 96
    static let cardRowInset: CGFloat = 16
    static let chipsTop: CGFloat = 8
    static let rowVerticalPadding: CGFloat = 10
    static let tileToTextGap: CGFloat = 12
    static let subtitleLineLimit = 2
    static let sectionTitleInset: CGFloat = groupMargin + 16
    static let sectionTitleTop: CGFloat = 16
    static let sectionTitleBottom: CGFloat = 8
    static let sectionTitleInk = PalTokens.textSecondary
    static let connectedTitle = String(localized: "On")
    static let rowTitleFont: Font = .body
    static let sectionTitleFont: Font = .footnote
    static let statusInset: CGFloat = 16
    static let detailTitleInset: CGFloat = 16
    static let detailSectionTop: CGFloat = 24
    static let infoRowMinHeight: CGFloat = 52
    static let heroTileRadius: CGFloat = 12
    static let waitsInHeader = true
    static let detailTextAlignment = TextAlignment.center
    static let detailFrameAlignment = Alignment.center
    static let statusTop: CGFloat = 16
    static let inkButtonWidth: CGFloat? = .infinity
    static let inkButtonHeight: CGFloat = 36
    #endif

    static func cardFill(_ theme: PalTheme) -> Color {
        #if os(macOS)
        PalTokens.elevated
        #else
        Color(theme.palette.groupedCard)
        #endif
    }

    static func cardStroke(_ theme: PalTheme) -> Color {
        #if os(macOS)
        PalTokens.panelBorder
        #else
        Color(theme.palette.cardStroke)
        #endif
    }

    static let statusRadius: CGFloat = PalMetrics.cardRadius
    static let failureRadius: CGFloat = 12

    static var dividerInset: CGFloat { rowInset + tileSize + tileToTextGap }

    static let sourceTileSize: CGFloat = ConnectRowMetrics.tileSize

    static let rowSubtitleFont: Font = .subheadline
    static let statusFont: Font = .subheadline
    static let paneTitleFont: Font = .ramp(iOS: .headline, mac: .title3, weight: .semibold)

    static func tileScale(for size: CGFloat) -> CGFloat { size / sourceTileSize }

    static func sourceRadius(for size: CGFloat, radius: CGFloat) -> CGFloat { radius / tileScale(for: size) }
}

struct ConnectTile<Content: View>: View {
    var size = ConnectMetrics.tileSize
    var radius = ConnectMetrics.tileRadius
    let content: (CGFloat) -> Content

    var body: some View {
        content(ConnectMetrics.sourceRadius(for: size, radius: radius))
            .scaleEffect(ConnectMetrics.tileScale(for: size))
            .frame(width: size, height: size)
    }
}
