import PalConnect
import PalDesign
import PalProtocol
import SwiftUI

struct ConnectorDetailsMargin: EnvironmentKey {
    static let defaultValue = PalMetrics.screenMargin
}

extension EnvironmentValues {
    var detailsMargin: CGFloat {
        get { self[ConnectorDetailsMargin.self] }
        set { self[ConnectorDetailsMargin.self] = newValue }
    }
}

struct ConnectorDetailsCard<Content: View>: View {
    @ViewBuilder let content: Content

    @Environment(\.detailsMargin) private var margin
    @Environment(\.hermesTheme) private var theme

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: ConnectMetrics.groupRadius, style: .continuous)
        VStack(spacing: 0) { content }
            .background(ConnectMetrics.cardFill(theme), in: shape)
            .overlay(shape.strokeBorder(ConnectMetrics.cardStroke(theme), lineWidth: 1))
            .clipShape(shape)
            .padding(.horizontal, margin)
    }
}

struct ConnectorDetailsSection<Content: View>: View {
    let title: String
    var count: Int?
    var identifier: String
    @ViewBuilder let content: Content

    @Environment(\.detailsMargin) private var margin

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                Text(title)
                if let count { Text("\(count)").fontWeight(.regular) }
            }
            .font(ConnectMetrics.sectionTitleFont)
            .foregroundStyle(ConnectMetrics.sectionTitleInk)
            .padding(.horizontal, margin + ConnectMetrics.detailTitleInset)
            .accessibilityElement(children: .combine)
            .accessibilityAddTraits(.isHeader)
            .accessibilityIdentifier("\(identifier)-title")
            content
        }
        .padding(.top, ConnectMetrics.detailSectionTop)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier(identifier)
    }
}

struct ConnectorDetailsFootnote: View {
    let text: String
    var identifier: String
    var solo = false

    @Environment(\.detailsMargin) private var margin

    var body: some View {
        Text(text)
            .font(ConnectRowMetrics.subtitleFont)
            .foregroundStyle(PalTokens.textTertiary)
            .fixedSize(horizontal: false, vertical: true)
            .padding(.horizontal, margin + 4)
            .padding(.top, solo ? 20 : 8)
            .accessibilityIdentifier(identifier)
    }
}

struct ConnectorDetailsDivider: View {
    var inset: CGFloat = ConnectMetrics.cardRowInset

    var body: some View {
        PalHairline().padding(.leading, inset)
    }
}

struct ConnectorInformationCard: View {
    let rows: [ConnectorInformationRow]

    var body: some View {
        ConnectorDetailsSection(title: String(localized: "Information"), identifier: "connectorDetailsInformation") {
            ConnectorDetailsCard {
                ForEach(Array(rows.enumerated()), id: \.element.id) { index, row in
                    if index > 0 { ConnectorDetailsDivider() }
                    informationRow(row)
                }
            }
        }
    }

    private func informationRow(_ row: ConnectorInformationRow) -> some View {
        HStack(spacing: 16) {
            Text(row.title)
                .font(.body)
                .foregroundStyle(PalTokens.textPrimary)
            Spacer(minLength: 0)
            if let link = row.link {
                Button { ExternalLink.open(link) } label: {
                    HStack(spacing: 6) {
                        Text(row.value).underline()
                        PalIcon("arrow.up.right", ink: .secondary).font(.ramp(iOS: .caption2, mac: .subheadline, weight: .semibold))
                    }
                    .font(.ramp(iOS: .subheadline, mac: .body))
                    .foregroundStyle(PalTokens.textSecondary)
                }
                .buttonStyle(.plain)
                .accessibilityIdentifier("connectorDetailsInfo-\(row.kind.rawValue)")
            } else {
                Text(row.value)
                    .font(.ramp(iOS: .subheadline, mac: .body))
                    .foregroundStyle(PalTokens.textSecondary)
                    .multilineTextAlignment(.trailing)
                    .lineLimit(2)
                    .accessibilityIdentifier("connectorDetailsInfo-\(row.kind.rawValue)")
            }
        }
        .padding(.horizontal, ConnectMetrics.cardRowInset)
        .frame(minHeight: ConnectMetrics.infoRowMinHeight)
    }
}

struct ConnectorSkillsCard: View {
    let skills: [ConnectorSkill]

    var body: some View {
        ConnectorDetailsSection(title: String(localized: "Skills"), count: skills.count, identifier: "connectorDetailsSkills") {
            ConnectorDetailsCard {
                ForEach(Array(skills.enumerated()), id: \.element.id) { index, skill in
                    if index > 0 { ConnectorDetailsDivider() }
                    HStack(alignment: .top, spacing: 14) {
                        PalIcon("sparkles", ink: .secondary)
                            .font(.ramp(iOS: .body, mac: .title2))
                            .frame(width: 22, height: 22)
                            .padding(.top, 1)
                        VStack(alignment: .leading, spacing: 2) {
                            Text(skill.title)
                                .font(.body)
                                .foregroundStyle(PalTokens.textPrimary)
                            if !skill.description.isEmpty {
                                Text(skill.description)
                                    .font(.ramp(iOS: .footnote, mac: .body))
                                    .foregroundStyle(PalTokens.textSecondary)
                                    .lineLimit(2)
                            }
                        }
                        Spacer(minLength: 0)
                    }
                    .padding(.horizontal, PalMetrics.screenMargin)
                    .padding(.vertical, 14)
                    .accessibilityElement(children: .combine)
                    .accessibilityIdentifier("connectorDetailsSkill-\(skill.name)")
                }
            }
        }
    }
}
