#if os(macOS)
import PalConnect
import PalDesign
import PalDiagnostics
import SwiftUI

struct ConnectAppsMacHeader: View {
    @Bindable var model: ConnectAppsModel

    var body: some View {
        let installed = model.macState.installed
        ConnectMacTitleBar(title: String(localized: "Connect apps")) {
            if !installed.isEmpty { installedButton(installed) }
        }
    }

    private func installedButton(_ installed: [ConnectInstalledItem]) -> some View {
        Button { model.showInstalled() } label: {
            HStack(spacing: 6) {
                Text("\(installed.count) connected")
                PalIcon("chevron.down", ink: .secondary).font(.caption.weight(.semibold))
            }
            .font(.body)
            .foregroundStyle(PalTokens.textPrimary)
            .padding(.horizontal, 8)
            .frame(minHeight: 24)
            .background(PalTokens.control, in: RoundedRectangle(cornerRadius: 8, style: .continuous))
            .contentShape(RoundedRectangle(cornerRadius: 8, style: .continuous))
        }
        .buttonStyle(.plain)
        .accessibilityLabel(Text("\(installed.count) connected"))
        .accessibilityIdentifier("connectAppsInstalledButton")
    }
}

struct ConnectMacTitleBar<Trailing: View>: View {
    let title: String
    @ViewBuilder let trailing: Trailing

    var body: some View {
        ZStack {
            Text(title)
                .font(ConnectMetrics.paneTitleFont)
                .foregroundStyle(PalTokens.textPrimary)
                .lineLimit(1)
                .accessibilityAddTraits(.isHeader)
                .padding(.horizontal, PalMetrics.macPanelTitleClearance + 90)
            HStack {
                Spacer(minLength: 0)
                trailing
            }
        }
        .padding(.horizontal, PalMetrics.cardGap)
        .frame(maxWidth: .infinity)
        .frame(height: MacMetrics.topBarHeight)
    }
}

struct ConnectAppsMacInstalled: View {
    @Bindable var model: ConnectAppsModel

    private var columns: [GridItem] {
        [GridItem(.flexible(), spacing: 18, alignment: .top), GridItem(.flexible(), spacing: 18, alignment: .top)]
    }

    var body: some View {
        let state = model.macState
        let installed = state.installed
        let count = ConnectMacLayout.visibleCount(total: installed.count, expanded: model.showsAllInstalled)
        VStack(spacing: 0) {
            ConnectMacTitleBar(title: String(localized: "Connect apps")) { EmptyView() }
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 0) {
                    Text("Manage plugins and skills")
                        .font(.title2.weight(.bold))
                        .foregroundStyle(PalTokens.textPrimary)
                        .padding(.top, 10)
                        .padding(.horizontal, PalMetrics.screenMargin + 2)
                        .accessibilityAddTraits(.isHeader)
                    Text("Installed")
                        .font(.headline)
                        .foregroundStyle(PalTokens.textPrimary)
                        .padding(.top, 14)
                        .padding(.horizontal, PalMetrics.screenMargin + 2)
                        .accessibilityAddTraits(.isHeader)
                    LazyVGrid(columns: columns, alignment: .leading, spacing: 4) {
                        ForEach(installed.prefix(count)) { item in installedRow(item) }
                    }
                    .padding(.horizontal, PalMetrics.screenMargin)
                    if installed.count > ConnectMacLayout.collapsedRowLimit {
                        Button(model.showsAllInstalled ? String(localized: "Show fewer") : String(localized: "Show all \(installed.count) plugins")) {
                            model.showsAllInstalled.toggle()
                        }
                        .buttonStyle(.plain)
                        .font(.body)
                        .foregroundStyle(PalTokens.textSecondary)
                        .padding(.top, 8)
                        .padding(.horizontal, PalMetrics.screenMargin + 6)
                        .accessibilityIdentifier("connectAppsInstalledShowAll")
                    }
                    if !state.privateSkills.isEmpty { privateSkills(state.privateSkills) }
                }
                .padding(.bottom, PalMetrics.cardGap)
            }
            .scrollIndicators(.automatic)
        }
        .overlay(alignment: .topLeading) {
            SheetGlassButton(leading: .back, clear: true, accessibilityIdentifier: "connectAppsInstalledBack") { model.leaveInstalled() }
                .padding(.top, PalMetrics.macPanelCloseTopInset)
                .padding(.leading, PalMetrics.macPanelCloseLeadingInset)
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("connectAppsInstalled")
    }

    private func privateSkills(_ skills: [InstalledSkill]) -> some View {
        Group {
            ConnectSectionTitle(title: String(localized: "Private skills"), identifier: "connectAppsPrivateSkillsTitle")
                .padding(.horizontal, ConnectMetrics.paneMargin - ConnectMetrics.sectionTitleInset)
            LazyVStack(alignment: .leading, spacing: 0) {
                ForEach(skills) { skill in
                    ConnectRow(
                        title: skill.name,
                        subtitle: skill.description.isEmpty
                            ? String(localized: "Created locally") : String(localized: "Created locally · \(skill.description)"),
                        identifier: "connectPrivateSkill-\(skill.id)",
                        icon: { ConnectGlyphTile() }, trailing: { EmptyView() }
                    )
                }
            }
            .padding(.horizontal, ConnectMetrics.paneMargin)
        }
    }

    private func installedRow(_ item: ConnectInstalledItem) -> some View {
        let app = item.app.flatMap { $0.opensDetails ? $0 : nil }
        return ConnectRow(
            title: item.name, subtitle: item.subtitle, identifier: "connectInstalled-\(item.id)",
            open: app.map { target in { model.openDetails(target) } }, opensWholeRow: app != nil,
            icon: { ConnectInstalledIcon(item: item) },
            trailing: {
                if app != nil { ConnectOpenMark(state: .connected) } else { ConnectConnectedMark() }
            }
        )
    }
}
#endif
