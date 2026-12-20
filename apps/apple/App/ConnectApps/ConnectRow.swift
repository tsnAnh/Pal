import PalConnect
import PalDesign
import SwiftUI

struct ConnectRow<Icon: View, Trailing: View>: View {
    let title: String
    let subtitle: String
    var problem = false
    let identifier: String
    var open: (() -> Void)?
    var opensWholeRow = false
    var inset = ConnectMetrics.rowInset
    private let icon: Icon
    private let trailing: Trailing

    @Environment(\.hermesTheme) private var theme
    @Environment(\.dynamicTypeSize) private var typeSize

    init(
        title: String, subtitle: String, problem: Bool = false, identifier: String, open: (() -> Void)? = nil, opensWholeRow: Bool = false,
        inset: CGFloat = ConnectMetrics.rowInset, @ViewBuilder icon: () -> Icon, @ViewBuilder trailing: () -> Trailing
    ) {
        self.title = title
        self.subtitle = subtitle
        self.problem = problem
        self.identifier = identifier
        self.open = open
        self.opensWholeRow = opensWholeRow
        self.inset = inset
        self.icon = icon()
        self.trailing = trailing()
    }

    private var stacked: Bool { typeSize.isAccessibilitySize }

    private var arrangement: AnyLayout {
        stacked
            ? AnyLayout(VStackLayout(alignment: .leading, spacing: 10))
            : AnyLayout(HStackLayout(spacing: ConnectMetrics.tileToTextGap))
    }

    private var subtitleLines: Int? { stacked ? nil : ConnectMetrics.subtitleLineLimit }

    private var leading: some View {
        HStack(alignment: stacked ? .top : .center, spacing: ConnectMetrics.tileToTextGap) {
            icon
            VStack(alignment: .leading, spacing: 2) {
                Text(title)
                    .font(ConnectMetrics.rowTitleFont)
                    .foregroundStyle(PalTokens.textPrimary)
                    .lineLimit(stacked ? nil : 1)
                if !subtitle.isEmpty {
                    Text(subtitle)
                        .font(ConnectMetrics.rowSubtitleFont)
                        .foregroundStyle(problem ? Color(theme.palette.destructive) : PalTokens.textSecondary)
                        .lineLimit(subtitleLines)
                        .multilineTextAlignment(.leading)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .accessibilityElement(children: .combine)
        }
    }

    var body: some View {
        Group {
            if let open, opensWholeRow {
                Button(action: open) {
                    arrangement {
                        leading
                        trailing
                    }
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityIdentifier("\(identifier)-open")
            } else if let open {
                arrangement {
                    Button(action: open) { leading.contentShape(Rectangle()) }
                        .buttonStyle(.plain)
                        .accessibilityIdentifier("\(identifier)-open")
                    trailing
                }
            } else {
                arrangement {
                    leading
                    trailing
                }
            }
        }
        .padding(.horizontal, inset)
        .padding(.vertical, ConnectMetrics.rowVerticalPadding)
        .frame(maxWidth: .infinity, minHeight: ConnectMetrics.rowMinHeight, alignment: .leading)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier(identifier)
    }
}

struct ConnectRowDivider: View {
    var inset = ConnectMetrics.dividerInset

    var body: some View {
        PalHairline().padding(.leading, inset)
    }
}

struct ConnectRows<Data: RandomAccessCollection, Row: View>: View where Data.Element: Identifiable {
    let data: Data
    let dividers: Bool
    let row: (Data.Element) -> Row

    init(_ data: Data, dividers: Bool = true, @ViewBuilder row: @escaping (Data.Element) -> Row) {
        self.data = data
        self.dividers = dividers
        self.row = row
    }

    var body: some View {
        VStack(spacing: 0) {
            ForEach(Array(data.enumerated()), id: \.element.id) { index, element in
                if dividers, index > 0 { ConnectRowDivider() }
                row(element)
            }
        }
    }
}

struct ConnectGroup<Content: View>: View {
    @ViewBuilder let content: Content

    @Environment(\.hermesTheme) private var theme

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: ConnectMetrics.groupRadius, style: .continuous)
        VStack(spacing: 0) { content }
            .frame(maxWidth: .infinity)
            .background(Color(theme.palette.groupedCard), in: shape)
            .overlay(shape.strokeBorder(Color(theme.palette.cardStroke), lineWidth: 1))
            .clipShape(shape)
            .padding(.horizontal, ConnectMetrics.groupMargin)
    }
}

struct ConnectSectionTitle: View {
    let title: String
    let identifier: String
    var action: (() -> Void)?

    var body: some View {
        if let action {
            Button(action: action) { label }
                .buttonStyle(.plain)
                .accessibilityAddTraits(.isHeader)
                .accessibilityIdentifier(identifier)
        } else {
            label
                .accessibilityElement(children: .combine)
                .accessibilityAddTraits(.isHeader)
                .accessibilityIdentifier(identifier)
        }
    }

    private var label: some View {
        Text(title)
            .font(ConnectMetrics.sectionTitleFont)
            .foregroundStyle(ConnectMetrics.sectionTitleInk)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, ConnectMetrics.sectionTitleInset)
            .padding(.top, ConnectMetrics.sectionTitleTop)
            .padding(.bottom, ConnectMetrics.sectionTitleBottom)
            .contentShape(Rectangle())
    }
}

struct ConnectInstalledIcon: View {
    let item: ConnectInstalledItem

    var body: some View {
        switch item.source {
        case .app(let app): ConnectorLogoTile(app: app, size: ConnectMetrics.tileSize, radius: ConnectMetrics.tileRadius)
        case .device(let id): DeviceTile(connector: id)
        }
    }
}

extension ConnectMacSection {
    var identifier: String {
        switch kind {
        case .connected: "connectAppsSection-connected"
        case .needsAttention: "connectAppsSection-attention"
        case .thisDevice: "connectAppsSection-device-this-device"
        case .featured: "connectAppsSection-featured"
        case .category(let name): "connectAppsSection-\(name)"
        case .results: "connectAppsSection-results"
        }
    }
}
