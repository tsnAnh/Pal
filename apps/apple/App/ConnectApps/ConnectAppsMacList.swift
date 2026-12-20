#if os(macOS)
import PalConnect
import PalDesign
import PalDevice
import PalDiagnostics
import PalProtocol
import SwiftUI

extension ConnectAppsList {
    var macBody: some View {
        let _ = PalPerf.event("connect.body.main") // swiftlint:disable:this redundant_discardable_let
        let state = model.macState
        return VStack(spacing: 0) {
            ConnectQueryField(text: $model.query)
                .padding(.horizontal, ConnectMetrics.paneMargin)
                .padding(.bottom, PalMetrics.captionToCardGap)
            ConnectAppsChips(model: model, bar: state.chips)
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 0) {
                    resumeBanner
                    macContent(state)
                    if !isEmptySearch { AddCustomConnectorButton { model.addCustomConnector() } }
                }
                .padding(.bottom, PalMetrics.cardGap)
            }
            .scrollIndicators(.automatic)
            .scrollDismissesKeyboard(.interactively)
        }
    }

    private var columnCount: Int {
        MacModalSizing.gridColumns(panelWidth: MacModalSizing.sheetSize(window: windowSize?.size ?? .zero).width)
    }

    private var columns: [GridItem] {
        Array(repeating: GridItem(.flexible(), spacing: 24, alignment: .top), count: columnCount)
    }

    private func macContent(_ state: ConnectMacState) -> some View {
        content { macLoaded(state) }
    }

    @ViewBuilder
    private func macLoaded(_ state: ConnectMacState) -> some View {
        let _ = model.noteListRendered() // swiftlint:disable:this redundant_discardable_let
        let searching = !model.trimmedQuery.isEmpty
        ForEach(state.sections) { group in macSection(group, deviceRows: state.deviceRows) }
        if searching {
            if state.sections.isEmpty, state.skills.isEmpty {
                macEmpty
            } else if !state.skills.isEmpty {
                skillResults(state.skills)
            }
        } else {
            SkillsCatalogEntry { model.showsSkills = true }
            capabilitiesSection
        }
    }

    private var macEmpty: some View {
        ConnectNoResults(query: model.trimmedQuery) { model.addCustomConnector() }
    }

    private func macSection(_ group: ConnectMacSectionEntries, deviceRows: [DeviceConnectorRow]) -> some View {
        let section = group.section
        let expanded = model.isExpanded(section)
        let count = section.visibleCount(expanded: expanded)
        let isDevice = section.kind == .thisDevice
        return VStack(alignment: .leading, spacing: 4) {
            HStack(alignment: .firstTextBaseline) {
                Text(section.title)
                    .font(ConnectMetrics.sectionTitleFont)
                    .foregroundStyle(PalTokens.textPrimary)
                    .accessibilityAddTraits(.isHeader)
                    .accessibilityIdentifier(section.identifier)
                Spacer()
                if section.hasViewAll {
                    Button(expanded ? String(localized: "Show fewer") : String(localized: "View all")) { model.toggleExpanded(section) }
                        .buttonStyle(.plain)
                        .font(ConnectMetrics.rowSubtitleFont)
                        .foregroundStyle(PalTokens.textSecondary)
                        .accessibilityIdentifier("connectAppsViewAll-\(section.id)")
                }
            }
            .padding(.horizontal, ConnectMetrics.sectionTitleInset)
            LazyVGrid(columns: columns, alignment: .leading, spacing: 0) {
                if isDevice {
                    ForEach(Array(deviceRows.prefix(count).enumerated()), id: \.element.id) { index, row in
                        VStack(spacing: 0) { divider(at: index); macDeviceRow(row) }
                    }
                } else {
                    ForEach(Array(group.entries.prefix(count).enumerated()), id: \.element.id) { index, entry in
                        VStack(spacing: 0) { divider(at: index); macRow(entry) }
                    }
                }
            }
        }
        .padding(.top, ConnectMetrics.sectionTitleTop)
        .padding(.horizontal, ConnectMetrics.paneMargin)
    }

    @ViewBuilder
    private func divider(at index: Int) -> some View {
        if index >= columnCount { PalHairline() }
    }

    private func macRow(_ entry: ConnectListEntry) -> some View {
        let opens = entry.app.opensDetails
        let wholeRow = opens && entry.row.state.showsOpenMark
        return ConnectRow(
            title: entry.row.name, subtitle: entry.row.summary, problem: entry.row.hasProblem, identifier: "connectApp-\(entry.app.id)",
            open: opens ? { model.openDetails(entry.app) } : nil, opensWholeRow: wholeRow,
            icon: { ConnectorLogoTile.row(entry.app) },
            trailing: {
                if wholeRow {
                    ConnectOpenMark(state: entry.row.state)
                } else {
                    ConnectCapsule(state: entry.row.state, identifier: "connectApp-\(entry.app.id)-action") {
                        model.performRowAction(entry.app, state: entry.row.state)
                    }
                }
            }
        )
    }

    private func macDeviceRow(_ row: DeviceConnectorRow) -> some View {
        let look = DeviceRowPresentation(row: row)
        let identifier = "deviceConnector-\(row.id.rawValue)"
        return ConnectRow(
            title: row.entry.title, subtitle: look.summary, identifier: identifier,
            icon: { DeviceTile(connector: row.id) },
            trailing: { macDeviceTrailing(look, id: row.id, identifier: identifier) }
        )
    }

    @ViewBuilder
    private func macDeviceTrailing(_ look: DeviceRowPresentation, id: DeviceConnectorID, identifier: String) -> some View {
        if model.devices.busy.contains(id) {
            ProgressView().controlSize(.small)
        } else if let title = look.buttonTitle {
            let localized = String(localized: String.LocalizationValue(title))
            switch look.action {
            case .allow:
                Button(localized) { Task { await model.devices.allow(id) } }
                    .glassButtonStyle()
                    .accessibilityIdentifier("\(identifier)-action")
            case .openSettings:
                Button(localized) { model.devices.openSettings(for: id) }
                    .glassButtonStyle()
                    .accessibilityIdentifier("\(identifier)-action")
            case nil:
                EmptyView()
            }
        }
    }
}
#endif
