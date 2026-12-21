import PalBotProfile
import PalConnect
import PalDesign
import SwiftUI

struct AppsLower: View {
    @Bindable var model: ConnectAppsModel

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            skills
            capabilities
            AddCustomConnectorButton { model.addCustomConnector() }
                .padding(.horizontal, AppsMetrics.margin - PalMetrics.screenMargin)
        }
    }

    private var skills: some View {
        AppsListCard {
            ConnectRow(
                title: String(localized: "Skills"), subtitle: String(localized: "Add skills \(model.botName) can use"),
                identifier: "connectAppsSection-skillsCatalog", open: { model.showsSkills = true }, opensWholeRow: true,
                inset: ConnectMetrics.cardRowInset,
                icon: { AppsGlyphTile(symbol: "sparkles") },
                trailing: { PalIcon("chevron.right", ink: .tertiary).font(.footnote.weight(.semibold)) }
            )
        }
        .padding(.top, AppsMetrics.sectionTop)
    }

    @ViewBuilder
    private var capabilities: some View {
        switch model.capabilitiesPhase {
        case .hidden:
            EmptyView()
        case .loading:
            title
            DelayedProgressView().controlSize(.small).frame(maxWidth: .infinity).padding(.vertical, PalMetrics.screenMargin)
                .accessibilityIdentifier("capabilitiesLoading")
        case .failed:
            title
            VStack(spacing: 10) {
                Text("Couldn't load capabilities")
                    .font(ConnectRowMetrics.subtitleFont)
                    .foregroundStyle(PalTokens.textSecondary)
                    .accessibilityIdentifier("capabilitiesError")
                CapabilityActionButton(title: String(localized: "Try again"), identifier: "capabilitiesRetry") {
                    Task { await model.loadCapabilities() }
                }
            }
            .frame(maxWidth: .infinity)
            .padding(.vertical, PalMetrics.screenMargin)
        case .ready(let rows):
            if !rows.isEmpty { loaded(rows) }
        }
    }

    private var title: some View {
        AppsBlockTitle(title: String(localized: "Capabilities"), identifier: "capabilitiesTitle")
    }

    private func loaded(_ rows: [CapabilityRow]) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            title
            ForEach(rows.groupedByState) { group in
                CapabilityGroupCaption(group: group)
                    .padding(.leading, AppsMetrics.margin - PalMetrics.screenMargin)
                AppsListCard {
                    ForEach(group.rows) { row in
                        CapabilityListRow(
                            row: row, isSavingKey: model.isSavingKey(for: row),
                            onSetKey: model.canSetKeys ? { model.beginKeyEntry(row, keyName: $0) } : nil
                        )
                    }
                }
            }
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("capabilitiesList")
    }
}

struct AppsGlyphTile: View {
    let symbol: String

    var body: some View {
        RoundedRectangle(cornerRadius: ConnectMetrics.tileSize * 0.25, style: .continuous)
            .fill(PalTokens.control)
            .frame(width: ConnectMetrics.tileSize, height: ConnectMetrics.tileSize)
            .overlay { PalIcon(symbol, ink: .secondary).font(.body) }
            .accessibilityHidden(true)
    }
}
