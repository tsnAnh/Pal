import PalConnect
import PalDesign
import SwiftUI

struct AppsChips: View {
    @Bindable var model: ConnectAppsModel
    let bar: ConnectChipBar
    let active: ConnectChip
    let reduced: Bool

    var body: some View {
        ScrollView(.horizontal) {
            HStack(spacing: PalMetrics.chipSpacing) { chips }
        }
        .contentMargins(.horizontal, AppsMetrics.margin, for: .scrollContent)
        .scrollIndicators(.hidden)
        .palHorizontalEdgeFade()
        .padding(.top, ConnectMetrics.chipsTop)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("connectAppsChips")
    }

    @ViewBuilder
    private var chips: some View {
        chip(String(localized: "All"), .all, identifier: "all")
        chip(model.devices.thisDevice.title, .thisDevice, identifier: "device")
        if !reduced {
            ForEach(bar.leading, id: \.self) { name in chip(name, .category(name), identifier: name) }
            if !bar.more.isEmpty { moreMenu }
        }
    }

    private func chip(_ title: String, _ value: ConnectChip, identifier: String) -> some View {
        FilterChip(
            title: title, isSelected: active == value, isCompact: ConnectMetrics.compactChips,
            accessibilityIdentifier: "connectAppsChip-\(identifier)"
        ) {
            model.selectChip(value)
        }
    }

    private var moreSelected: Bool { bar.moreIsSelected(active) }

    private var moreTitle: String {
        if moreSelected, case .category(let name) = active { name } else { String(localized: "More") }
    }

    private var moreMenu: some View {
        Menu {
            ForEach(bar.more, id: \.self) { name in
                Button(name) { model.selectChip(.category(name)) }
            }
        } label: {
            FilterChipLabel(title: moreTitle, isSelected: moreSelected, trailingSymbol: "chevron.down", isCompact: ConnectMetrics.compactChips)
        }
        .menuStyle(.button)
        .buttonStyle(.plain)
        .menuIndicator(.hidden)
        .fixedSize()
        .accessibilityIdentifier("connectAppsChip-more")
    }
}

struct AppsChipsSkeleton: View {
    private let widths: [CGFloat] = [24, 60, 84, 90]

    var body: some View {
        HStack(spacing: PalMetrics.chipSpacing) {
            ForEach(widths, id: \.self) { width in
                AppsSkeletonShape(width: width)
                    .padding(.horizontal, PalMetrics.chipHorizontalPadding)
                    .frame(minHeight: ConnectMetrics.compactChips ? PalMetrics.chipCompactHeight : PalMetrics.chipHeight)
                    .background(PalTokens.chipFill, in: Capsule())
            }
        }
        .padding(.horizontal, AppsMetrics.margin)
        .padding(.top, ConnectMetrics.chipsTop)
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityHidden(true)
    }
}
