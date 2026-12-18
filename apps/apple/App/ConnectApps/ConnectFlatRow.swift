import PalConnect
import PalDesign
import SwiftUI

struct ConnectFlatRow<Icon: View, Trailing: View>: View {
    let title: String
    let subtitle: String
    let problem: Bool
    let identifier: String
    var open: (() -> Void)?
    var opensWholeRow = false
    private let icon: Icon
    private let trailing: Trailing

    @Environment(\.hermesTheme) private var theme

    init(
        title: String, subtitle: String, problem: Bool = false, identifier: String, open: (() -> Void)? = nil, opensWholeRow: Bool = false,
        @ViewBuilder icon: () -> Icon, @ViewBuilder trailing: () -> Trailing
    ) {
        self.title = title
        self.subtitle = subtitle
        self.problem = problem
        self.identifier = identifier
        self.open = open
        self.opensWholeRow = opensWholeRow
        self.icon = icon()
        self.trailing = trailing()
    }

    private var leading: some View {
        HStack(spacing: ConnectRowMetrics.tileToTextGap) {
            icon
            VStack(alignment: .leading, spacing: 2) {
                Text(title)
                    .font(ConnectRowMetrics.titleFont)
                    .foregroundStyle(PalTokens.textPrimary)
                    .lineLimit(1)
                if !subtitle.isEmpty {
                    Text(subtitle)
                        .font(ConnectRowMetrics.subtitleFont)
                        .foregroundStyle(problem ? Color(theme.palette.destructive) : PalTokens.textSecondary)
                        .lineLimit(ConnectRowMetrics.summaryLineLimit)
                        .multilineTextAlignment(.leading)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .accessibilityElement(children: .combine)
        }
    }

    var body: some View {
        HStack(spacing: ConnectRowMetrics.tileToTextGap) {
            if let open {
                if opensWholeRow {
                    Button(action: open) {
                        HStack(spacing: ConnectRowMetrics.tileToTextGap) {
                            leading
                            trailing
                        }
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityIdentifier("\(identifier)-open")
                } else {
                    Button(action: open) { leading.contentShape(Rectangle()) }
                        .buttonStyle(.plain)
                        .accessibilityIdentifier("\(identifier)-open")
                    trailing
                }
            } else {
                leading
                trailing
            }
        }
        .padding(.horizontal, PalMetrics.screenMargin)
        .padding(.vertical, ConnectRowMetrics.verticalPadding)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier(identifier)
    }
}

struct ConnectRowDivider: View {
    static let inset = PalMetrics.screenMargin + ConnectRowMetrics.tileSize + ConnectRowMetrics.tileToTextGap

    var body: some View {
        PalHairline().padding(.leading, Self.inset)
    }
}

struct ConnectFlatRows<Data: RandomAccessCollection, Row: View>: View where Data.Element: Identifiable {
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

struct ConnectFlatSectionHeader: View {
    let title: String
    let identifier: String
    var action: (() -> Void)?

    var body: some View {
        if let action {
            Button(action: action) { label(showsChevron: true) }
                .buttonStyle(.plain)
                .accessibilityAddTraits(.isHeader)
                .accessibilityIdentifier(identifier)
        } else {
            label(showsChevron: false)
                .accessibilityElement(children: .combine)
                .accessibilityAddTraits(.isHeader)
                .accessibilityIdentifier(identifier)
        }
    }

    private func label(showsChevron: Bool) -> some View {
        HStack(spacing: 8) {
            Text(title)
                .font(.ramp(iOS: .headline, mac: .title3, weight: .semibold))
                .foregroundStyle(PalTokens.textPrimary)
            Spacer(minLength: 0)
            if showsChevron {
                PalIcon("chevron.right", ink: .tertiary)
                    .font(.ramp(iOS: .caption, mac: .callout, weight: .semibold))
                    .accessibilityHidden(true)
            }
        }
        .padding(.horizontal, PalMetrics.screenMargin)
        .padding(.top, 22)
        .padding(.bottom, 6)
        .contentShape(Rectangle())
    }
}

struct ConnectInstalledIcon: View {
    let item: ConnectInstalledItem

    var body: some View {
        switch item.source {
        case .app(let app): ConnectorLogoTile(app: app)
        case .device(let id): DeviceTile(connector: id)
        }
    }
}

extension ConnectMacSection {
    var identifier: String {
        switch kind {
        case .needsAttention: "connectAppsSection-attention"
        case .thisDevice: "connectAppsSection-device-this-device"
        case .featured: "connectAppsSection-featured"
        case .category(let name): "connectAppsSection-\(name)"
        case .results: "connectAppsSection-results"
        }
    }
}
