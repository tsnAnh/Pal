import PalConnect
import PalDesign
import SwiftUI

struct AppsInstalledList: View {
    @Bindable var model: ConnectAppsModel

    private var dividerInset: CGFloat { ConnectMetrics.cardRowInset + ConnectMetrics.tileSize + ConnectMetrics.tileToTextGap }

    var body: some View {
        let workbench = model.workbench
        let installed = workbench.installed
        let count = ConnectAppsLayout.visibleCount(total: installed.count, expanded: model.showsAllInstalled)
        ScrollView {
            LazyVStack(alignment: .leading, spacing: 0) {
                AppsBlockTitle(title: String(localized: "\(model.botName) is using", table: "PermissionAccess"), identifier: "connectAppsInstalledTitle")
                AppsListCard {
                    ConnectRows(Array(installed.prefix(count)), dividerInset: dividerInset) { item in installedRow(item) }
                }
                if installed.count > ConnectAppsLayout.collapsedRowLimit { showAll(installed.count) }
                if !workbench.privateSkills.isEmpty { privateSkills(workbench.privateSkills) }
            }
            .padding(.bottom, AppsMetrics.margin)
        }
        .scrollIndicators(.automatic)
    }

    private func showAll(_ total: Int) -> some View {
        Button { model.showsAllInstalled.toggle() } label: {
            Text(model.showsAllInstalled ? String(localized: "Show fewer") : String(localized: "Show all \(total) apps"))
                .font(AppsMetrics.sideFont)
                .foregroundStyle(PalTokens.textSecondary)
                .padding(.vertical, 10)
                .frame(maxWidth: .infinity)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityIdentifier("connectAppsInstalledShowAll")
    }

    private func installedRow(_ item: ConnectInstalledItem) -> some View {
        let app = item.app.opensDetails ? item.app : nil
        return ConnectRow(
            title: item.name, subtitle: item.subtitle, problem: item.needsSignIn, identifier: "connectInstalled-\(item.id)",
            open: app.map { target in { model.openDetails(target) } }, opensWholeRow: app != nil, inset: ConnectMetrics.cardRowInset,
            icon: { ConnectorLogoTile.row(item.app) },
            trailing: {
                if app != nil { ConnectOpenMark(state: item.entry.row.state) } else { ConnectConnectedMark() }
            }
        )
    }

    private func privateSkills(_ skills: [InstalledSkill]) -> some View {
        VStack(spacing: 0) {
            AppsBlockTitle(title: String(localized: "Private skills"), identifier: "connectAppsPrivateSkillsTitle")
            AppsListCard {
                ConnectRows(skills, dividerInset: dividerInset) { skill in
                    ConnectRow(
                        title: skill.name,
                        subtitle: skill.description.isEmpty
                            ? String(localized: "Created locally") : String(localized: "Created locally · \(skill.description)"),
                        identifier: "connectPrivateSkill-\(skill.id)", inset: ConnectMetrics.cardRowInset,
                        icon: { ConnectGlyphTile() }, trailing: { EmptyView() }
                    )
                }
            }
        }
    }
}
