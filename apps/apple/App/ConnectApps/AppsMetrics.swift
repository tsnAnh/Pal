import PalDesign
import SwiftUI

enum AppsMetrics {
    #if os(macOS)
    static let margin: CGFloat = 28
    static let tile: CGFloat = 44
    static let tileCell: CGFloat = 64
    static let tileGap: CGFloat = 14
    static let slabRadius: CGFloat = 18
    static let slabPadding: CGFloat = 14
    static let cardWidth: CGFloat = 214
    static let cardHeight: CGFloat = 148
    static let cardRadius: CGFloat = 18
    static let cardPadding: CGFloat = 12
    static let listRadius: CGFloat = 12
    static let pillHeight: CGFloat = 30
    static let pillAvatar: CGFloat = 22
    static let pillMaxWidth: CGFloat = 190
    static let emptyTile: CGFloat = 56
    #else
    static let margin: CGFloat = 16
    static let tile: CGFloat = 58
    static let tileCell: CGFloat = 76
    static let tileGap: CGFloat = 16
    static let slabRadius: CGFloat = 22
    static let slabPadding: CGFloat = 12
    static let cardWidth: CGFloat = 230
    static let cardHeight: CGFloat = 156
    static let cardRadius: CGFloat = 22
    static let cardPadding: CGFloat = 14
    static let listRadius: CGFloat = 16
    static let pillHeight: CGFloat = 36
    static let pillAvatar: CGFloat = 26
    static let pillMaxWidth: CGFloat = 210
    static let emptyTile: CGFloat = 64
    #endif

    static let deskAvatar: CGFloat = 26
    static let cardLogo: CGFloat = 36
    static let permissionHeight: CGFloat = 46
    static let permissionRadius: CGFloat = 14
    static let permissionLogo: CGFloat = 26
    static let badge: CGFloat = 20
    static let sectionTop: CGFloat = 22
    static let sectionBottom: CGFloat = 9
    static let blockGap: CGFloat = 14

    static let sectionTitleFont: Font = .ramp(iOS: .subheadline, mac: .body, weight: .semibold)
    static let sideFont: Font = .ramp(iOS: .footnote, mac: .callout)
    static let tileLabelFont: Font = .ramp(iOS: .caption, mac: .subheadline)
    static let cardNameFont: Font = .ramp(iOS: .subheadline, mac: .body, weight: .semibold)
    static let cardTextFont: Font = .ramp(iOS: .caption, mac: .callout)
    static let pillFont: Font = .ramp(iOS: .subheadline, mac: .callout)
    static let buttonFont: Font = .ramp(iOS: .footnote, mac: .callout, weight: .medium)
}

struct AppsBlockTitle<Trailing: View>: View {
    let title: String
    let identifier: String
    @ViewBuilder let trailing: Trailing

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            Text(title)
                .font(AppsMetrics.sectionTitleFont)
                .foregroundStyle(PalTokens.textPrimary)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
                .accessibilityAddTraits(.isHeader)
                .accessibilityIdentifier(identifier)
            trailing
        }
        .padding(.horizontal, AppsMetrics.margin + 4)
        .padding(.top, AppsMetrics.sectionTop)
        .padding(.bottom, AppsMetrics.sectionBottom)
    }
}

extension AppsBlockTitle where Trailing == EmptyView {
    init(title: String, identifier: String) {
        self.init(title: title, identifier: identifier, trailing: { EmptyView() })
    }
}

struct AppsTextAction: View {
    let title: String
    let identifier: String
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            Text(title)
                .font(AppsMetrics.sideFont)
                .foregroundStyle(PalTokens.textTertiary)
                .lineLimit(1)
                .fixedSize()
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityIdentifier(identifier)
    }
}

struct AppsSkeletonShape: View {
    var width: CGFloat?
    var height: CGFloat = 11
    var radius: CGFloat = 6

    var body: some View {
        RoundedRectangle(cornerRadius: radius, style: .continuous)
            .fill(PalTokens.textPrimary.opacity(0.08))
            .frame(width: width, height: height)
            .accessibilityHidden(true)
    }
}
